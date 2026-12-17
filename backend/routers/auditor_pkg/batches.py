"""
Audit batches and allocation cycles.

Allocation is where the whole design meets: charts are drawn least-seen-first,
a clean quota is taken off the top, each remaining chart resolves to a stored
set or the generator, and every result is materialised and frozen. Nothing
downstream re-derives a claim.
"""

import random
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from database import get_db
from models import (
    AnswerKey, AuditAllocationCycle, AuditAssignment, AuditBatch, AuditChartDraft, AuditKeySet,
    AuditBatchAuditor, AuditResult, AuditSession, AuditSource, BatchStatus,
    Chart,
)
from services import session_claim, session_events
from services.allocation import draw_for_person
from services.audit_observations import load_observations_bulk, summarise
from services.audit_allocation import (
    assign_intents, build_assignment, build_corpus, new_token, resolve_quotas,
    resolve_source,
)
from services.code_enrichment import (ccmcc_label, chapter_label,
                                      enrich_codes, lookup, pcs_axis_labels)
from .shared import (
    audit_key_for, audit_keys_for_charts, chart_pool, get_batch_or_404,
    mutation_config, parse_specialty, require_passphrase, scoring_config,
    sets_by_chart,
)

router = APIRouter()

ALLOCATION_MODES = {"auto", "guided", "manual"}
class AuditorEntry(BaseModel):
    name: str
    emp_id: str = ""


class BatchCreate(BaseModel):
    name: str
    specialty: str
    categories: list[str] = []
    difficulties: list[str] = []
    charts_per_auditor: int = 5
    auditors: list[AuditorEntry]
    created_by: str
    allocation_mode: str = "guided"
    quota_clean: Optional[int] = None
    quota_manual: Optional[int] = None
    quota_auto: Optional[int] = None
    clean_share: int = 30
    difficulty_tier: Optional[str] = None
    show_results_to_auditor: bool = False
    use_dpo: bool = False


class AllocationRun(BaseModel):
    charts_per_auditor: Optional[int] = None
    run_by: str
    exclude_auditors: list[str] = []
    manual_chart_ids: list[int] = []
    manual_set_ids: dict[int, int] = Field(default_factory=dict)
    # Late arrivals: allocate ONLY these auditors (name or emp id) into the
    # LATEST cycle rather than opening a new one, so they sit the same cycle as
    # everyone else and get the same chart versions. Empty = normal run.
    late_auditors: list[str] = []


@router.post("/batches")
def create_batch(payload: BatchCreate, db: Session = Depends(get_db)):
    specialty = parse_specialty(payload.specialty)
    mode = (payload.allocation_mode or "guided").lower()
    if mode not in ALLOCATION_MODES:
        raise HTTPException(400, f"allocation_mode must be one of {sorted(ALLOCATION_MODES)}")
    if payload.charts_per_auditor < 1:
        raise HTTPException(400, "charts_per_auditor must be at least 1")
    if not 0 <= payload.clean_share <= 100:
        raise HTTPException(400, "clean_share must be between 0 and 100")

    if mode == "guided":
        quotas = [payload.quota_clean, payload.quota_manual, payload.quota_auto]
        if any(q is not None for q in quotas):
            clean, manual, auto = (max(0, q or 0) for q in quotas)
            total = clean + manual + auto
            if total > payload.charts_per_auditor:
                raise HTTPException(
                    400,
                    f"Those add up to {total} charts but each auditor gets "
                    f"{payload.charts_per_auditor}. The clean quota is filled "
                    f"first, so the rest would be silently dropped.")
            # A session of nothing but clean charts measures restraint and
            # nothing else — it cannot report detection at all. The clean-share
            # path already guarantees one opportunity chart by flooring; an
            # explicit quota must not be a way around that.
            if clean >= payload.charts_per_auditor:
                raise HTTPException(
                    400,
                    f"{clean} clean of {payload.charts_per_auditor} leaves nothing "
                    f"to find. Keep at least one chart carrying errors, or the "
                    f"session can only measure whether they left it alone.")
    elif mode == "manual" and payload.quota_clean is not None:
        clean = max(0, payload.quota_clean or 0)
        if clean >= payload.charts_per_auditor:
            raise HTTPException(
                400,
                f"{clean} clean of {payload.charts_per_auditor} leaves nothing "
                f"to find. Keep at least one chart carrying errors, or the "
                f"session can only measure whether they left it alone.")

    seen_emp = set()
    auditors, skipped = [], []
    for a in payload.auditors:
        name, emp = a.name.strip(), (a.emp_id or "").strip()
        if not name or not emp or emp in seen_emp:
            skipped.append(f"{name or 'Unnamed'}{f' ({emp})' if emp else ''}")
            continue
        auditors.append((name, emp))
        seen_emp.add(emp)
    if not auditors:
        raise HTTPException(400, "At least one auditor with a valid name and Emp ID is required")

    batch = AuditBatch(
        name=payload.name, specialty=specialty,
        categories=payload.categories, difficulties=payload.difficulties,
        charts_per_auditor=payload.charts_per_auditor,
        allocation_mode=mode,
        quota_clean=payload.quota_clean, quota_manual=payload.quota_manual,
        quota_auto=payload.quota_auto, clean_share=payload.clean_share,
        difficulty_tier=payload.difficulty_tier,
        show_results_to_auditor=payload.show_results_to_auditor,
        use_dpo=payload.use_dpo,
        created_by=payload.created_by, status=BatchStatus.OPEN,
        notes=[], tags=[],
    )
    db.add(batch)
    db.flush()
    for name, emp in auditors:
        db.add(AuditBatchAuditor(batch_id=batch.id, auditor_name=name, emp_id=emp))
    db.commit()

    return {"batch_id": batch.id, "name": batch.name,
            "skipped_duplicates": skipped}


@router.get("/batches")
def list_batches(status: Optional[str] = None,
                 search: Optional[str] = None,
                 limit: int = Query(50, le=200),
                 offset: int = Query(0, ge=0),
                 db: Session = Depends(get_db)):
    """
    Paged, and counted in SQL.

    This used to load every auditor, assignment and result row in the database
    and tally them in Python — three full table scans to render a list of
    names. It is fine at a dozen batches and quietly fatal at a thousand.
    """
    q = db.query(AuditBatch)
    if search:
        q = q.filter(AuditBatch.name.ilike(f"%{search.strip()}%"))
    # Counts come from the whole filtered set, not the page. Counting loaded
    # rows told a trainer there were no closed batches whenever the closed ones
    # happened to fall past the first page.
    status_counts = dict(q.with_entities(AuditBatch.status, func.count())
                         .group_by(AuditBatch.status).all())
    if status:
        q = q.filter(AuditBatch.status == status)
    total = q.count()
    batches = q.order_by(AuditBatch.id.desc()).limit(limit).offset(offset).all()
    ids = [b.id for b in batches]

    def _counts(model, column):
        if not ids:
            return {}
        rows = (db.query(column, func.count())
                .filter(column.in_(ids)).group_by(column).all())
        return {bid: n for bid, n in rows}

    auditor_counts = _counts(AuditBatchAuditor, AuditBatchAuditor.batch_id)
    assigned_counts = _counts(AuditAssignment, AuditAssignment.batch_id)
    scored_counts = _counts(AuditResult, AuditResult.batch_id)

    now = datetime.utcnow()

    def _days_open(b: AuditBatch):
        """
        How long an open batch has been sitting. The list groups by age and
        flags anything stale, so a batch nobody finished does not simply
        scroll away.
        """
        if not b.created_at or b.status != BatchStatus.OPEN:
            return None
        return (now - b.created_at.replace(tzinfo=None)).days

    return {"batches": [{
        "id": b.id, "name": b.name, "specialty": b.specialty.value,
        "status": b.status.value, "created_by": b.created_by,
        "created_at": b.created_at.isoformat() if b.created_at else None,
        "closed_at": b.closed_at.isoformat() if b.closed_at else None,
        "days_open": _days_open(b),
        "charts_per_auditor": b.charts_per_auditor,
        "allocation_mode": b.allocation_mode,
        "auditors": auditor_counts.get(b.id, 0),
        "assigned": assigned_counts.get(b.id, 0),
        "scored": scored_counts.get(b.id, 0),
    } for b in batches],
        "total": total, "limit": limit, "offset": offset,
        "counts": {
            "open": status_counts.get(BatchStatus.OPEN, 0),
            "closed": status_counts.get(BatchStatus.CLOSED, 0),
            "all": sum(status_counts.values()),
        }}


@router.get("/batches/export.xlsx")
def export_batch_list(status: Optional[str] = None, search: Optional[str] = None,
                      db: Session = Depends(get_db)):
    """
    The batch list as filtered on screen, every matching row — PracticeLab has
    had this; the Auditor module had not. Declared before /batches/{batch_id}
    so the literal path is not read as an id. Pages through list_batches so the
    counting stays in SQL.
    """
    import io
    from fastapi.responses import StreamingResponse
    from services.audit_export import export_batch_list as build
    from services.download_headers import content_disposition
    rows, offset = [], 0
    while True:
        page = list_batches(status=status, search=search, limit=200, offset=offset, db=db)
        rows += page["batches"]
        offset += 200
        if offset >= page["total"]:
            break
    return StreamingResponse(
        io.BytesIO(build(rows)),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=content_disposition("Audit_Batches.xlsx", "Audit_Batches.xlsx"))


@router.get("/batches/{batch_id}")
def get_batch(batch_id: int, db: Session = Depends(get_db)):
    batch = get_batch_or_404(db, batch_id)
    auditors = (db.query(AuditBatchAuditor)
                .filter(AuditBatchAuditor.batch_id == batch_id).all())
    cycles = (db.query(AuditAllocationCycle)
              .filter(AuditAllocationCycle.batch_id == batch_id)
              .order_by(AuditAllocationCycle.cycle_number).all())
    assignments = (db.query(AuditAssignment, Chart)
                   .join(Chart, Chart.id == AuditAssignment.chart_id)
                   .filter(AuditAssignment.batch_id == batch_id).all())
    result_rows = db.query(AuditResult).filter(AuditResult.batch_id == batch_id).all()
    result_assignment_ids = {r.assignment_id for r in result_rows if r.assignment_id}
    result_legacy = {(r.auditor_name, r.chart_id): r for r in result_rows}
    sessions = (db.query(AuditSession)
                .filter(AuditSession.batch_id == batch_id).all())
    name_counts: dict[str, int] = {}
    for a in auditors:
        name_counts[a.auditor_name] = name_counts.get(a.auditor_name, 0) + 1

    by_auditor: dict[str, list] = {}
    for a, chart in assignments:
        key = _auditor_display(a.auditor_name, a.emp_id,
                               show_emp=name_counts.get(a.auditor_name, 0) > 1)
        scored = a.id in result_assignment_ids or (
            not result_assignment_ids and (a.auditor_name, a.chart_id) in result_legacy)
        by_auditor.setdefault(key, []).append({
            "assignment_id": a.id, "chart_id": a.chart_id,
            "auditor_name": a.auditor_name, "emp_id": a.emp_id,
            "chart_number": chart.chart_number, "category": chart.category,
            "cycle_id": a.cycle_id,
            # Trainer-side vocabulary only. The auditor is never told which
            # type a chart is, before or after — charts recycle, and a labelled
            # clean chart is an answer key if they meet it again.
            "source": a.source.value,
            "planting_count": len(a.ground_truth or []),
            "query_expected": a.query_expected,
            "opened": a.opened_at is not None,
            "scored": scored,
        })

    pending_scoring = sum(1 for a, _c in assignments
                          if a.id not in result_assignment_ids
                          and (result_assignment_ids
                               or (a.auditor_name, a.chart_id) not in result_legacy))
    return {
        "id": batch.id, "name": batch.name, "specialty": batch.specialty.value,
        "status": batch.status.value, "created_by": batch.created_by,
        "created_at": batch.created_at.isoformat() if batch.created_at else None,
        "closed_at": batch.closed_at.isoformat() if batch.closed_at else None,
        "closed_by": batch.closed_by,
        "charts_per_auditor": batch.charts_per_auditor,
        "allocation_mode": batch.allocation_mode,
        "clean_share": batch.clean_share,
        "quota_clean": batch.quota_clean, "quota_manual": batch.quota_manual,
        "quota_auto": batch.quota_auto,
        "difficulty_tier": batch.difficulty_tier,
        "show_results_to_auditor": bool(batch.show_results_to_auditor),
        "use_dpo": bool(getattr(batch, "use_dpo", False)),
        "results": _release_counts(db, batch),
        "categories": batch.categories or [], "difficulties": batch.difficulties or [],
        "auditors": [{"name": a.auditor_name, "emp_id": a.emp_id} for a in auditors],
        "assignments": by_auditor,
        "pending_scoring": pending_scoring,
        "tokens_by_cycle": _tokens_by_cycle(sessions),
        "allocation_cycles": [{
            "id": c.id, "cycle_number": c.cycle_number,
            "run_at": c.run_at.isoformat() if c.run_at else None,
            "run_by": c.run_by, "charts_allocated": c.charts_allocated,
            "pool_notes": c.pool_notes or [],
        } for c in cycles],
    }


def _tokens_by_cycle(sessions) -> dict:
    out: dict[str, list] = {}
    for s in sessions:
        out.setdefault(str(s.cycle_id), []).append({
            "auditor_name": s.auditor_name, "token": s.token,
            "emp_id": s.emp_id,
            "status": s.status, "session_id": s.id,
            # A browser is holding this session now — what a trainer asked
            # "why can't they get in?" needs to see before releasing it.
            "held": bool(s.active_device) and s.status != "submitted"
                    and not session_claim.is_stale(s.last_seen_at),
        })
    return out


@router.post("/batches/{batch_id}/run-allocation")
def run_allocation(batch_id: int, payload: AllocationRun, db: Session = Depends(get_db)):
    """
    Draw charts, build claims, freeze them, and issue an access code each.

    The order is deliberate: the clean quota comes off the top BEFORE any
    chart is checked for a stored set, so a curated chart is sometimes handed
    over untouched. If clean were a fixed subset of charts, auditors would
    learn which numbers to skim.
    """
    batch = get_batch_or_404(db, batch_id)
    if batch.status != BatchStatus.OPEN:
        raise HTTPException(400, "Audit batch is closed — cannot run allocation")

    all_auditors = (db.query(AuditBatchAuditor)
                    .filter(AuditBatchAuditor.batch_id == batch_id).all())
    if not all_auditors:
        raise HTTPException(400, "No auditors in this batch")
    excluded = {n.strip().lower() for n in payload.exclude_auditors}
    auditors = [a for a in all_auditors
                if _auditor_key(a.auditor_name, a.emp_id).lower() not in excluded
                and a.auditor_name.strip().lower() not in excluded
                and (a.emp_id or "").strip().lower() not in excluded]
    if not auditors:
        raise HTTPException(400, "All auditors are excluded")
    late = {n.strip().lower() for n in payload.late_auditors if n.strip()}
    last = (db.query(AuditAllocationCycle)
            .filter(AuditAllocationCycle.batch_id == batch_id)
            .order_by(AuditAllocationCycle.cycle_number.desc()).first())
    if late:
        if last is None:
            raise HTTPException(400, "No allocation has run yet — run one for everyone first.")
        auditors = [a for a in auditors
                    if _auditor_key(a.auditor_name, a.emp_id).lower() in late
                    or a.auditor_name.strip().lower() in late]
        holding = {_auditor_key(x.auditor_name, x.emp_id).lower() for x in db.query(AuditSession)
                   .filter(AuditSession.batch_id == batch_id, AuditSession.cycle_id == last.id).all()}
        auditors = [a for a in auditors
                    if _auditor_key(a.auditor_name, a.emp_id).lower() not in holding]
        if not auditors:
            raise HTTPException(400, "Everyone named already has a code in the current cycle.")

    want = payload.charts_per_auditor or batch.charts_per_auditor
    if want < 1:
        raise HTTPException(400, "charts_per_auditor must be at least 1")

    pool = chart_pool(db, batch)
    if late and batch.allocation_mode == "manual" and not payload.manual_chart_ids:
        # Hand-picked: the cycle's charts were the trainer's pick, which is not
        # stored, so a late auditor gets the charts that cycle actually used.
        used = {a.chart_id for a in db.query(AuditAssignment.chart_id).filter(
            AuditAssignment.batch_id == batch_id, AuditAssignment.cycle_id == last.id).all()}
        pool = [c for c in pool if c.id in used]
    if payload.manual_chart_ids:
        allowed = set(payload.manual_chart_ids)
        picked = [c for c in pool if c.id in allowed]
        # A chart the trainer picked that is not in the pool was excluded for a
        # reason — retired, wrong specialty, or no answer key. Saying so beats
        # allocating a shorter list than they asked for without comment.
        missing = allowed - {c.id for c in picked}
        if missing:
            names = {c.id: c.chart_number for c in db.query(Chart).filter(
                Chart.id.in_(missing)).all()}
            notes_prefix = ", ".join(names.get(i, str(i)) for i in sorted(missing))
            raise HTTPException(
                400,
                f"These charts cannot be audited in this batch: {notes_prefix}. "
                f"A chart must be active, in this specialty, and have an answer "
                f"key before errors can be introduced into it.")
        pool = picked
    if not pool:
        raise HTTPException(
            400, "No charts match this batch's filters that also have an answer key")

    pinned_sets: dict[int, AuditKeySet] = {}
    if payload.manual_set_ids:
        if batch.allocation_mode != "manual":
            raise HTTPException(
                400, "Specific audit key versions can only be selected in Hand-picked mode")
        pool_ids = {c.id for c in pool}
        extra = set(payload.manual_set_ids) - pool_ids
        if extra:
            names = {c.id: c.chart_number for c in db.query(Chart).filter(
                Chart.id.in_(extra)).all()}
            detail = ", ".join(names.get(i, str(i)) for i in sorted(extra))
            raise HTTPException(
                400,
                f"Specific audit key versions were selected for chart(s) not in "
                f"this hand-picked run: {detail}.")
        wanted_sets = set(payload.manual_set_ids.values())
        found = {
            s.id: s for s in db.query(AuditKeySet)
            .filter(AuditKeySet.id.in_(wanted_sets)).all()
        }
        missing = wanted_sets - set(found)
        if missing:
            raise HTTPException(
                400, f"Audit key version(s) not found: {', '.join(map(str, sorted(missing)))}")
        for chart_id, set_id in payload.manual_set_ids.items():
            row = found[set_id]
            if row.chart_id != chart_id:
                chart = db.query(Chart).filter(Chart.id == chart_id).first()
                raise HTTPException(
                    400,
                    f"Audit key version {set_id} does not belong to "
                    f"{chart.chart_number if chart else chart_id}.")
            pinned_sets[chart_id] = row

    existing = (db.query(AuditAssignment)
                .filter(AuditAssignment.batch_id == batch_id).all())
    seen_counts: dict[str, dict] = {}
    prior_sets: dict[str, list] = {}
    by_cycle: dict[tuple, set] = {}
    # How many cycles each chart has already been handed out in. Drives which
    # authored version the next encounter produces — see resolve_source.
    chart_uses: dict[int, set] = {}
    for a in existing:
        key = _auditor_key(a.auditor_name, a.emp_id)
        # Joining the current cycle late must see the use count everyone else
        # in it saw, or rotation hands the newcomer a different version.
        if not (late and a.cycle_id == last.id):
            chart_uses.setdefault(a.chart_id, set()).add(a.cycle_id)
        seen_counts.setdefault(key, {})
        seen_counts[key][a.chart_id] = seen_counts[key].get(a.chart_id, 0) + 1
        by_cycle.setdefault((key, a.cycle_id), set()).add(a.chart_id)
    for (key, _cycle), ids in by_cycle.items():
        prior_sets.setdefault(key, []).append(ids)

    if late:
        cycle, cycle_number = last, last.cycle_number
    else:
        cycle_number = (last.cycle_number + 1) if last else 1
        cycle = AuditAllocationCycle(
            batch_id=batch_id, cycle_number=cycle_number, run_by=payload.run_by,
            charts_allocated=0, pool_notes=[])
        db.add(cycle)
        db.flush()

    # Per chart rather than one query, because E/M charts read a different
    # table. audit_key_for is the single place that knows which.
    # One query for the ordinary keys rather than one per chart. This was the
    # third of three N+1 loops in this function, and the first one to run.
    keys = {cid: k for cid, k in audit_keys_for_charts(db, pool).items()
            if k is not None}
    corpus = build_corpus(db.query(AnswerKey).filter(
        AnswerKey.specialty == batch.specialty).all(), db)
    mcfg = mutation_config(db, batch.specialty)
    all_sets = sets_by_chart(db, [c.id for c in pool])

    # What real coders actually got wrong on these charts, diffed against the
    # CURRENT answer key so a key that has since been corrected cannot
    # resurrect a stale "error". Harvested once per cycle rather than per
    # auditor — the observations are a property of the chart.
    # One query for the whole pool. This was one per chart, which is free
    # against a local file and seconds of sequential round trips against a
    # remote database — the reason "Run allocation" sat greyed out.
    observed = load_observations_bulk(db, [c.id for c in pool], keys)

    # Every code this run can issue, checked against the table in one query.
    # Codes were drawn with no check at all, so a clash with any existing
    # session failed the whole allocation on the unique index.
    from services.session_tokens import unique_tokens
    codes = unique_tokens(db, new_token, "audit_sessions", "token", len(auditors))

    total, notes, issued = 0, [], []
    for auditor in auditors:
        auditor_key = _auditor_key(auditor.auditor_name, auditor.emp_id)
        counts = seen_counts.get(auditor_key, {})
        drawn, note = draw_for_person(
            pool, counts, prior_sets.get(auditor_key, []), want)
        if note.get("message"):
            notes.append(f"{_auditor_display(auditor.auditor_name, auditor.emp_id)}: {note['message']}")
        if not drawn:
            continue

        quotas = resolve_quotas(
            batch.allocation_mode, len(drawn), batch.clean_share,
            batch.quota_clean, batch.quota_manual, batch.quota_auto)
        # Which POSITIONS get which treatment is random; how many is not. The
        # quota guarantees the mix a coin flip would only approximate — and
        # that now covers the authored/generated split, not just clean.
        rng = random.Random(f"{batch_id}:{cycle_number}:{auditor_key}")
        intents, quota_notes = assign_intents(drawn, quotas, all_sets, rng)
        for msg in quota_notes:
            notes.append(f"{_auditor_display(auditor.auditor_name, auditor.emp_id)}: {msg}")

        for idx, chart in enumerate(drawn):
            # Version follows the chart's own use count, so it is the same for
            # every auditor in this cycle and different from last encounter.
            intent = intents[idx]
            if chart.id in pinned_sets:
                # Hand-picked version choice is an explicit trainer decision:
                # use that authored set even if the clean quota landed here.
                source, key_set = AuditSource.MANUAL, pinned_sets[chart.id]
            else:
                source, key_set = resolve_source(
                    chart.id, intent == "clean",
                    all_sets if intent != "auto" else {},
                    len(chart_uses.get(chart.id, ())))
            built = build_assignment(
                chart, keys.get(chart.id), source, key_set,
                cycle_number=cycle_number, cfg=mcfg, corpus=corpus,
                tier=batch.difficulty_tier,
                observations=observed.get(chart.id))
            db.add(AuditAssignment(
                batch_id=batch_id, cycle_id=cycle.id,
                auditor_name=auditor.auditor_name, emp_id=auditor.emp_id,
                specialty=chart.specialty,
                **built))
            total += 1

        session = AuditSession(
            batch_id=batch_id, cycle_id=cycle.id,
            auditor_name=auditor.auditor_name, emp_id=auditor.emp_id,
            specialty=batch.specialty, token=codes.pop(),
            chart_ids=[c.id for c in drawn], status="in_progress",
            show_results_to_auditor=bool(batch.show_results_to_auditor))
        db.add(session)
        issued.append({"auditor_name": auditor.auditor_name, "emp_id": auditor.emp_id,
                       "token": session.token,
                       "charts": len(drawn)})

    if late:
        cycle.charts_allocated = (cycle.charts_allocated or 0) + total
        cycle.pool_notes = list(cycle.pool_notes or []) + notes
    else:
        cycle.charts_allocated = total
        cycle.pool_notes = notes
    db.commit()
    return {"cycle_id": cycle.id, "cycle_number": cycle_number,
            "charts_allocated": total, "pool_notes": notes, "access_codes": issued}


class AddAuditors(BaseModel):
    auditors: list[AuditorEntry]
    added_by: str = ""
    # Also hand them charts and a code in the current cycle, in the same step.
    allocate: bool = True


@router.post("/batches/{batch_id}/auditors")
def add_auditors(batch_id: int, payload: AddAuditors, db: Session = Depends(get_db)):
    """
    Add auditors who were missed to an open batch — the PracticeLab
    add-coders twin. Someone already on the roster (same emp id, or same name)
    is skipped. With `allocate`, they are also given charts and a code in the
    CURRENT cycle, so they sit it with everyone else.
    """
    batch = get_batch_or_404(db, batch_id)
    if batch.status != BatchStatus.OPEN:
        raise HTTPException(400, "Cannot add auditors to a closed batch")
    roster = db.query(AuditBatchAuditor).filter(AuditBatchAuditor.batch_id == batch_id).all()
    names = {a.auditor_name.strip().lower() for a in roster}
    emps = {(a.emp_id or "").strip().lower() for a in roster if (a.emp_id or "").strip()}
    added, skipped = [], []
    for entry in payload.auditors:
        name, emp = entry.name.strip(), (entry.emp_id or "").strip()
        if not name:
            continue
        if name.lower() in names or (emp and emp.lower() in emps):
            skipped.append(name)
            continue
        db.add(AuditBatchAuditor(batch_id=batch_id, auditor_name=name, emp_id=emp or None))
        names.add(name.lower())
        if emp:
            emps.add(emp.lower())
        added.append({"name": name, "emp_id": emp or None})
        session_events.record(db, "auditor", batch_id, "add", actor=payload.added_by,
                              person=name, emp_id=emp or None,
                              details="Added to the roster late.")
    db.commit()

    issued: list = []
    has_cycle = db.query(AuditAllocationCycle.id).filter(
        AuditAllocationCycle.batch_id == batch_id).first() is not None
    if payload.allocate and added and has_cycle:
        out = run_allocation(batch_id, AllocationRun(
            run_by=payload.added_by or "Trainer",
            late_auditors=[a["emp_id"] or a["name"] for a in added]), db)
        issued = out["access_codes"]
    return {"added": added, "skipped_duplicates": skipped, "access_codes": issued,
            "allocated": bool(issued)}


@router.get("/batches/{batch_id}/plantings")
def review_plantings(batch_id: int, auditor: Optional[str] = None,
                     limit: int = Query(100, le=500),
                     offset: int = Query(0, ge=0),
                     include_claim: bool = False,
                     db: Session = Depends(get_db)):
    """
    What was planted, for the trainer, after allocation has run.

    This is the QA step that replaced a mandatory pre-release preview: see
    everything, and regenerate anything that looks wrong before the auditor
    opens it.
    """
    get_batch_or_404(db, batch_id)
    q = (db.query(AuditAssignment, Chart)
         .join(Chart, Chart.id == AuditAssignment.chart_id)
         .filter(AuditAssignment.batch_id == batch_id))
    if auditor:
        key_emp, key_name = _split_auditor_key(auditor)
        if key_emp:
            q = q.filter(AuditAssignment.emp_id == key_emp)
        elif key_name:
            q = q.filter(or_(AuditAssignment.emp_id == key_name,
                             AuditAssignment.auditor_name == key_name))
    total = q.count()
    rows = (q.order_by(AuditAssignment.auditor_name, Chart.chart_number)
            .limit(limit).offset(offset).all())

    # What each planted code IS. This screen is the QA step before an auditor
    # sees the chart, and judging whether "0DTJ4ZZ should be 0DTJ0ZZ" is a
    # sensible thing to ask means knowing that it is a change of approach on a
    # resection of the appendix. Built once for the page rather than per row.
    described = enrich_codes(db, [
        (p.get("section"), p.get(field))
        for a, _c in rows for p in (a.ground_truth or [])
        for field in ("correct_value", "claim_value")])

    def _caption(planting: dict) -> dict:
        out = {}
        for field, name in (("correct_value", "correct"), ("claim_value", "claim")):
            info = lookup(described, planting.get("section"), planting.get(field))
            if not info:
                continue
            axes = pcs_axis_labels(info)
            out[name] = {
                "description": info.get("description"),
                "chapter": chapter_label(info),
                # A secondary's severity is the reason it was chosen to break,
                # so it belongs on the row a trainer is judging.
                "cc_mcc": (ccmcc_label(info)
                           if str(planting.get("section") or "").upper() == "SDX"
                           else None),
                "pcs": axes or None,
            }
        return out
    # The claim is the heaviest thing on the row and the screen does not render
    # it — a batch of 500 assignments was shipping 500 full claims to draw a
    # list of summaries.
    return {"total": total, "limit": limit, "offset": offset,
            "plantings": [{
        "assignment_id": a.id, "auditor_name": a.auditor_name, "emp_id": a.emp_id,
        "chart_id": a.chart_id, "chart_number": c.chart_number,
        "source": a.source.value, "set_id": a.set_id, "seed": a.seed,
        "query_expected": a.query_expected,
        "opened": a.opened_at is not None,
        "locked": a.opened_at is not None,
        "ground_truth": [{**p, "codes": _caption(p)}
                         for p in (a.ground_truth or [])],
        **({"claim": a.claim or {}} if include_claim else {}),
    } for a, c in rows]}


class RegeneratePayload(BaseModel):
    run_by: str = "Trainer"


@router.post("/assignments/{assignment_id}/regenerate")
def regenerate_assignment(assignment_id: int, payload: RegeneratePayload,
                          db: Session = Depends(get_db)):
    """
    Reroll one assignment's plantings — the escape hatch for a claim that
    looks wrong.

    Allowed only until the auditor opens it. After that the claim is what they
    saw, and changing it would rewrite the question after the answer.
    """
    a = db.query(AuditAssignment).filter(AuditAssignment.id == assignment_id).first()
    if not a:
        raise HTTPException(404, "Assignment not found")
    if a.opened_at is not None:
        raise HTTPException(
            409, "The auditor has already opened this chart — its claim is now the record")
    batch = get_batch_or_404(db, a.batch_id)
    if batch.status != BatchStatus.OPEN:
        raise HTTPException(409, "This audit batch is closed")

    chart = db.query(Chart).filter(Chart.id == a.chart_id).first()
    key = audit_key_for(db, chart)
    if not key:
        raise HTTPException(400, "This chart has no answer key")

    corpus = build_corpus(db.query(AnswerKey).filter(
        AnswerKey.specialty == batch.specialty).all(), db)
    # A different seed, or the reroll returns exactly what it replaced.
    a.seed = (a.seed or 0) + 7919
    from services.audit_mutation import generate
    claim, truth = generate(key, chart.specialty, seed=a.seed,
                            cfg=mutation_config(db, chart.specialty), corpus=corpus,
                            tier=batch.difficulty_tier,
                            # Whether this chart may carry the 99285/99291
                            # question. Only a trainer who read it can say.
                            cc_boundary=getattr(key, "cc_boundary", None))
    a.claim, a.ground_truth = claim, truth
    a.source = AuditSource.AUTO
    a.set_id = None
    db.commit()
    return {"regenerated": True, "assignment_id": a.id,
            "planting_count": len(truth), "seed": a.seed}


@router.get("/batches/{batch_id}/export")
def export_batch(batch_id: int, db: Session = Depends(get_db)):
    """Per-chart scores and the findings behind them, as Excel."""
    import io
    from fastapi.responses import StreamingResponse
    from services.audit_export import export_batch_results
    from services.download_headers import content_disposition

    batch = get_batch_or_404(db, batch_id)
    rows = (db.query(AuditResult, Chart)
            .join(Chart, Chart.id == AuditResult.chart_id)
            .filter(AuditResult.batch_id == batch_id)
            .order_by(AuditResult.auditor_name, Chart.chart_number).all())
    sids = {r.session_id for r, _c in rows if r.session_id}
    drafts = {(d.session_id, d.chart_id): d for d in db.query(AuditChartDraft)
              .filter(AuditChartDraft.session_id.in_(sids)).all()} if sids else {}

    charts = [{
        "auditor_name": r.auditor_name, "emp_id": r.emp_id,
        "chart_number": c.chart_number, "is_clean": r.is_clean,
        "audit_accuracy": r.audit_accuracy,
        "add_found": r.add_found, "add_planted": r.add_planted,
        "add_accuracy": r.add_accuracy,
        "revise_found": r.revise_found, "revise_planted": r.revise_planted,
        "revise_accuracy": r.revise_accuracy,
        "delete_found": r.delete_found, "delete_planted": r.delete_planted,
        "delete_accuracy": r.delete_accuracy,
        "drg_impacting_found": r.drg_impacting_found,
        "drg_impacting_planted": r.drg_impacting_planted,
        "over_calls": r.over_calls, "over_call_tier": r.over_call_tier,
        "over_call_deduction": r.over_call_deduction,
        "query_expected": r.query_expected, "query_flagged": r.query_flagged,
        "query_correct": r.query_correct,
        "detected_not_corrected": r.detected_not_corrected,
        "outcomes": r.feedback or [],
        # What the auditor typed on the chart travels with the result.
        "query_text": (drafts[(r.session_id, r.chart_id)].query_text or "")
        if (r.session_id, r.chart_id) in drafts else "",
        "auditor_notes": (drafts[(r.session_id, r.chart_id)].auditor_notes or "")
        if (r.session_id, r.chart_id) in drafts else "",
    } for r, c in rows]

    from routers.auditor_pkg.analytics import by_auditor, overview
    summary = overview(batch_id=batch_id, db=db) if rows else None
    listing = by_auditor(batch_id=batch_id, limit=500, db=db)
    data = export_batch_results(batch.name, charts, summary,
                                auditors=listing["auditors"],
                                pass_threshold=listing["pass_threshold"])
    return StreamingResponse(
        io.BytesIO(data),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=content_disposition(f"{batch.name}_Audit_Results.xlsx",
                                    "Audit_Results.xlsx"))


@router.get("/batches/{batch_id}/report.pdf")
def batch_report_pdf(batch_id: int, db: Session = Depends(get_db)):
    """Audit batch performance report, as PDF."""
    import io
    from fastapi.responses import StreamingResponse
    from services.download_headers import content_disposition
    from services.pdf_report_service import generate_audit_batch_report_pdf
    from routers.auditor_pkg.analytics import (
        by_auditor, detection_patterns, overview,
    )

    batch = get_batch_or_404(db, batch_id)
    summary = overview(batch_id=batch_id, db=db)
    if not summary.get("charts"):
        raise HTTPException(status_code=404, detail="No scored audit results yet for this batch")
    data = {
        "batch": {
            "id": batch.id,
            "name": batch.name,
            "specialty": batch.specialty.value,
            "status": batch.status.value,
        },
        "overview": summary,
        "auditors": by_auditor(batch_id=batch_id, limit=500, db=db)["auditors"],
        "detection": detection_patterns(batch_id=batch_id, scan_limit=20000, db=db),
    }
    # The codes behind what the batch missed, described — as the coder batch
    # report carries them.
    from services.audit_insights import missed_codes
    data["missed_codes"] = missed_codes(
        db, db.query(AuditResult).filter(AuditResult.batch_id == batch_id).all())
    pdf_bytes = generate_audit_batch_report_pdf(data)
    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers=content_disposition(f"{batch.name}_Audit_Batch_Report.pdf",
                                    "Audit_Batch_Report.pdf"))


class BatchDpo(BaseModel):
    use_dpo: bool


@router.patch("/batches/{batch_id}/dpo")
def set_batch_dpo(batch_id: int, payload: BatchDpo, db: Session = Depends(get_db)):
    """
    Show or hide the auditor's Accuracy (DPO) — the counterpart of PracticeLab's
    batch scoring switch, and ungated as that one is. Nothing is rescored: the
    figure is always computed (it is half the Audit Score); this decides only
    whether the auditor sees it.
    """
    batch = get_batch_or_404(db, batch_id)
    batch.use_dpo = bool(payload.use_dpo)
    db.commit()
    return {"batch_id": batch.id, "use_dpo": batch.use_dpo}


def _release_counts(db: Session, batch: AuditBatch) -> dict:
    """Whether this batch's auditors can see their results, and who has submitted."""
    rows = (db.query(AuditSession.status, func.count(AuditSession.id))
            .filter(AuditSession.batch_id == batch.id)
            .group_by(AuditSession.status).all())
    total = sum(n for _s, n in rows)
    submitted = sum(n for s_, n in rows if s_ == "submitted")
    rel = batch.results_released_at
    return {
        "on_submit": bool(batch.show_results_to_auditor),
        "released_at": rel.isoformat() if rel else None,
        "released_by": batch.results_released_by,
        "submitted": submitted, "not_submitted": total - submitted,
    }


class ResultsRelease(BaseModel):
    trainer_name: str = ""


@router.post("/batches/{batch_id}/release-results")
def release_batch_results(batch_id: int, payload: ResultsRelease, db: Session = Depends(get_db)):
    """
    Let every auditor who has submitted see their results; anyone submitting
    afterwards sees theirs on submitting. Never waits for the whole batch and
    works on a closed batch. No passphrase; the trainer's name is logged.
    """
    from datetime import timezone
    batch = get_batch_or_404(db, batch_id)
    who = (payload.trainer_name or "").strip() or "Trainer"
    batch.results_released_at = datetime.now(timezone.utc)
    batch.results_released_by = who
    db.flush()
    st = _release_counts(db, batch)
    session_events.record(
        db, "auditor", batch_id, "results-release", actor=who,
        details=f"Results released to {st['submitted']} submitted ({st['not_submitted']} not yet submitted).")
    db.commit()
    return _release_counts(db, batch)


@router.post("/batches/{batch_id}/withdraw-results")
def withdraw_batch_results(batch_id: int, payload: ResultsRelease, db: Session = Depends(get_db)):
    """Hide results again at once, however they were released — one statement for the sessions."""
    batch = get_batch_or_404(db, batch_id)
    batch.results_released_at = None
    batch.results_released_by = None
    batch.show_results_to_auditor = False
    (db.query(AuditSession).filter(AuditSession.batch_id == batch_id)
     .update({AuditSession.show_results_to_auditor: False}, synchronize_session=False))
    session_events.record(db, "auditor", batch_id, "results-withdraw", actor=payload.trainer_name,
                          details="Results withdrawn; auditors no longer see them.")
    db.commit()
    return _release_counts(db, batch)


class BatchClose(BaseModel):
    closed_by: str


@router.post("/batches/{batch_id}/close")
def close_batch(batch_id: int, payload: BatchClose, db: Session = Depends(get_db)):
    batch = get_batch_or_404(db, batch_id)
    if batch.status == BatchStatus.CLOSED:
        raise HTTPException(400, "Already closed")
    result_rows = db.query(AuditResult).filter(AuditResult.batch_id == batch_id).all()
    scored_assignment_ids = {r.assignment_id for r in result_rows if r.assignment_id}
    scored_legacy = {(r.auditor_name, r.chart_id) for r in result_rows}
    outstanding = [a for a in db.query(AuditAssignment).filter(
        AuditAssignment.batch_id == batch_id).all()
        if a.id not in scored_assignment_ids
        and (scored_assignment_ids
             or (a.auditor_name, a.chart_id) not in scored_legacy)]
    if outstanding:
        raise HTTPException(
            400, f"{len(outstanding)} assigned chart(s) have not been submitted yet")
    batch.status = BatchStatus.CLOSED
    batch.closed_at = datetime.utcnow()
    batch.closed_by = payload.closed_by
    db.commit()
    return {"closed": True, "batch_id": batch_id}


class BatchForceClose(BaseModel):
    closed_by: str
    reason: str
    passphrase: str


@router.post("/batches/{batch_id}/force-close")
def force_close_batch(batch_id: int, payload: BatchForceClose,
                      db: Session = Depends(get_db)):
    """
    Close a batch with sessions still outstanding.

    The ordinary close refuses while any assigned chart is unsubmitted, which
    is right — closing turns scores into the record, and a batch closed with
    half its work missing reports a cohort that never happened. But refusing
    was the ONLY behaviour, so an auditor who left, or simply never sat their
    session, left the batch open permanently with no way out. PracticeLab has
    had force-close since it was built; this is the same escape hatch.

    Passphrase-gated and the reason is required, because a forced close has to
    explain itself to whoever reads the analytics later.
    """
    require_passphrase(payload.passphrase, "force-close an audit batch")
    if not payload.reason.strip():
        raise HTTPException(400, "A reason is required to force-close a batch")
    batch = get_batch_or_404(db, batch_id)
    if batch.status == BatchStatus.CLOSED:
        raise HTTPException(400, "Already closed")
    batch.status = BatchStatus.CLOSED
    batch.closed_at = datetime.utcnow()
    batch.closed_by = payload.closed_by
    batch.force_closed = True
    batch.force_close_reason = payload.reason.strip()
    db.commit()
    return {"closed": True, "forced": True, "batch_id": batch_id}


class BatchReopen(BaseModel):
    reopened_by: str
    passphrase: str


@router.post("/batches/{batch_id}/reopen")
def reopen_batch(batch_id: int, payload: BatchReopen, db: Session = Depends(get_db)):
    require_passphrase(payload.passphrase, "reopen an audit batch")
    batch = get_batch_or_404(db, batch_id)
    batch.status = BatchStatus.OPEN
    batch.closed_at = None
    batch.closed_by = None
    db.commit()
    return {"reopened": True, "batch_id": batch_id}


def _auditor_key(name: str, emp_id: Optional[str]) -> str:
    emp = (emp_id or "").strip()
    return emp or name.strip()


def _auditor_display(name: str, emp_id: Optional[str], show_emp: bool = True) -> str:
    emp = (emp_id or "").strip()
    return f"{name} ({emp})" if emp and show_emp else name


def _split_auditor_key(raw: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    if not raw:
        return None, None
    if "||" in raw:
        emp, name = raw.split("||", 1)
        return emp or None, name or None
    text = raw.strip()
    return None, text or None


@router.get("/batches/{batch_id}/session-events")
def auditor_session_events(batch_id: int, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
         db: Session = Depends(get_db)):
    """Who was released, reissued, added or joined on this batch, newest first (paged)."""
    return session_events.recent(db, "auditor", batch_id, limit=limit, offset=offset)
