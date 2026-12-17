"""
The auditor's own session, and the trainer's view of what came back.

Everything the auditor sees is served from the FROZEN assignment. The claim is
read, never rebuilt — rebuilding it from the answer key would shift what they
were shown if that key were edited mid-session, and re-running the generator
would depend on config that may since have been tuned.

Nothing served to the auditor names the chart's type. Charts recycle through
cycles, so telling someone a chart was clean hands them the answer if they meet
it again.
"""

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import or_
from sqlalchemy.orm import Session

from database import get_db
from services import results_release, session_claim, session_events
from services.session_view_window import assert_view_open
from models import (
    AuditAssignment, AuditBatch, AuditBatchAuditor, AuditChartDraft,
    AuditResult, AuditSession, Chart, PassFail, Specialty,
)
from services.audit_scoring import score_chart, score_session
from .shared import (
    QUERY_SPECIALTIES, assert_batch_open, fields_for, form_spec, scoring_config,
    sections_for_chart,
)

router = APIRouter()

VERDICTS = {"no_changes", "needs_changes"}


class Finding(BaseModel):
    section: str
    action: str
    field: Optional[str] = None
    line: Optional[int] = None
    claim_value: Optional[str] = None
    correct_value: Optional[str] = None
    poa: Optional[str] = None
    modifier: Optional[str] = None
    units: Optional[str] = None
    ccmcc: Optional[str] = None


class ChartWork(BaseModel):
    chart_id: int
    section_verdicts: dict = {}
    findings: list[Finding] = []
    query_flag: bool = False
    query_text: Optional[str] = None
    auditor_notes: Optional[str] = None
    flagged: bool = False


class SaveDraft(BaseModel):
    charts: list[ChartWork]
    # Which browser is saving. Optional, so an older client keeps working.
    device: str = ""


class SubmitSession(BaseModel):
    charts: list[ChartWork]
    device: str = ""


# ── auditor-facing ───────────────────────────────────────────────────────────

@router.get("/sessions/by-token/{token}")
def open_session(token: str, device: str = Query(default=""),
                 db: Session = Depends(get_db)):
    """
    Open a session by access code — the auditor's only credential.

    Opening a chart LOCKS its claim: a trainer may reroll plantings up to this
    moment and not afterwards, because from here the claim is what the auditor
    saw.

    It also claims the SESSION for one device. The access code was the whole
    credential, so the same code opened anywhere worked everywhere at once.
    See services/session_claim for why the claim expires rather than locking.
    """
    sess = db.query(AuditSession).filter(AuditSession.token == token.strip()).first()
    if not sess:
        raise HTTPException(404, "Access code not recognised")
    # A submitted code opens for a few days, then not at all (session_view_window).
    # A release after submission starts that window from the release.
    assert_view_open(sess.status, _view_start(db, sess))

    # A submitted session is a record to read, not work to hold.
    if sess.status != "submitted":
        holder = session_claim.check(sess.active_device, sess.last_seen_at, device)
        sess.active_device = holder
        sess.last_seen_at = datetime.now(timezone.utc)
        db.commit()

    assignments = (db.query(AuditAssignment, Chart)
                   .join(Chart, Chart.id == AuditAssignment.chart_id)
                   .filter(AuditAssignment.batch_id == sess.batch_id,
                           AuditAssignment.cycle_id == sess.cycle_id,
                           _assignment_owner_filter(sess))
                   .order_by(Chart.chart_number).all())

    if sess.status == "in_progress":
        now = datetime.utcnow()
        if sess.started_at is None:
            sess.started_at = now
        for a, _c in assignments:
            if a.opened_at is None:
                a.opened_at = now
        db.commit()

    if sess.status == "submitted":
        # The summary too, when results are released: an auditor reopening
        # their link must see the same score tiles they saw on submitting.
        rows = db.query(AuditResult).filter(AuditResult.session_id == sess.id).all()
        summary = (_session_summary(score_session([_score_from_row(r) for r in rows],
                                                  scoring_config(db))) if rows else None)
        summary, results = _for_auditor(db, sess, summary, _auditor_results(db, sess))
        return {**_session_header(sess, _shows(db, sess)),
                "pass_threshold": scoring_config(db).pass_threshold,
                "summary": summary, "charts": [], "results": results}

    drafts = {d.chart_id: d for d in db.query(AuditChartDraft)
              .filter(AuditChartDraft.session_id == sess.id).all()}

    return {
        **_session_header(sess, _shows(db, sess)),
        "form": form_spec(sess.specialty),
        "charts": [{
            "chart_id": a.chart_id,
            "chart_number": chart.chart_number,
            "category": chart.category,
            # The claim as presented. Nothing here says whether anything was
            # planted in it, and the panel must render it identically either
            # way — an empty state drawn differently is a tell.
            "claim": a.claim or {},
            # Which sections this chart is actually reviewed on. E/M is not
            # uniform: a preventive visit or one levelled by time is not graded
            # on medical decision making, so asking for an MDM verdict there
            # asks for a judgement that carries no weight. Keyed on category,
            # which is a property of the encounter and already visible from the
            # claim — never on whether anything was planted.
            "sections": sections_for_chart(db, chart, sess.specialty),
            "draft": None if a.chart_id not in drafts else {
                "section_verdicts": drafts[a.chart_id].section_verdicts or {},
                "findings": drafts[a.chart_id].findings or [],
                "query_flag": bool(drafts[a.chart_id].query_flag),
                "query_text": drafts[a.chart_id].query_text,
                "auditor_notes": drafts[a.chart_id].auditor_notes,
                "flagged": bool(drafts[a.chart_id].flagged),
            },
        } for a, chart in assignments],
    }


def _released_at(db: Session, sess: AuditSession):
    b = db.query(AuditBatch).filter(AuditBatch.id == sess.batch_id).first()
    return getattr(b, "results_released_at", None)


def _shows(db: Session, sess: AuditSession) -> bool:
    """Results show when set at issue, or once the trainer releases the batch."""
    return results_release.visible(sess.show_results_to_auditor, _released_at(db, sess))


def _view_start(db: Session, sess: AuditSession):
    return results_release.view_start(sess.show_results_to_auditor,
                                      _released_at(db, sess), sess.submitted_at)


def _session_header(sess: AuditSession, shows: bool = False) -> dict:
    return {
        "session_id": sess.id,
        "auditor_name": sess.auditor_name,
        "emp_id": sess.emp_id,
        "specialty": sess.specialty.value,
        "status": sess.status,
        "supports_query": sess.specialty in QUERY_SPECIALTIES,
        "show_results": shows,
        "submitted_at": (sess.submitted_at.isoformat()
                         if sess.submitted_at else None),
    }


@router.post("/sessions/{session_id}/save-draft")
def save_draft(session_id: int, payload: SaveDraft, db: Session = Depends(get_db)):
    sess = db.query(AuditSession).filter(AuditSession.id == session_id).first()
    if not sess:
        raise HTTPException(404, "Session not found")
    if sess.status == "submitted":
        raise HTTPException(400, "This session has already been submitted")

    # An auditor working is an auditor present. Without this the claim was set
    # when the session opened and never refreshed, so a long sitting went stale
    # while the person was still in it.
    if payload.device and sess.active_device in (None, payload.device):
        sess.active_device = payload.device
        sess.last_seen_at = datetime.now(timezone.utc)

    # A draft may only be saved against a chart this session was actually
    # allocated. Without this an access code could write draft rows for any
    # chart in the library, and those rows would sit there unscored and
    # unexplained.
    allowed = {a.chart_id for a in db.query(AuditAssignment.chart_id).filter(
        AuditAssignment.batch_id == sess.batch_id,
        AuditAssignment.cycle_id == sess.cycle_id,
        _assignment_owner_filter(sess)).all()}
    stray = [w.chart_id for w in payload.charts if w.chart_id not in allowed]
    if stray:
        raise HTTPException(
            400, f"Chart(s) {stray} are not part of this session")

    for work in payload.charts:
        _upsert_draft(db, session_id, work)
    db.commit()
    return {"saved": len(payload.charts)}


def _upsert_draft(db: Session, session_id: int, work: ChartWork) -> AuditChartDraft:
    row = (db.query(AuditChartDraft)
           .filter(AuditChartDraft.session_id == session_id,
                   AuditChartDraft.chart_id == work.chart_id).first())
    if row is None:
        row = AuditChartDraft(session_id=session_id, chart_id=work.chart_id)
        db.add(row)
    row.section_verdicts = work.section_verdicts or {}
    row.findings = [f.model_dump() for f in work.findings]
    row.query_flag = bool(work.query_flag)
    row.query_text = work.query_text
    row.auditor_notes = work.auditor_notes
    row.flagged = bool(work.flagged)
    return row


class ReleaseSession(BaseModel):
    released_by: str = ""


@router.post("/sessions/{session_id}/release")
def release_session(session_id: int, payload: ReleaseSession,
                    db: Session = Depends(get_db)):
    """
    Let go of the browser holding this session. See the PracticeLab twin.

    The claim expires on its own after silence, which covers a closed tab or a
    closed browser. It does not cover the browser TAG changing while the
    session is live — a different browser, a private window, cleared site data
    — where an auditor is refused entry to their own work and told to close a
    device that is the one in front of them.
    """
    sess = db.query(AuditSession).filter(AuditSession.id == session_id).first()
    if not sess:
        raise HTTPException(404, "Session not found")
    sess.active_device = None
    sess.last_seen_at = None
    session_events.record(
        db, "auditor", sess.batch_id, "release", actor=payload.released_by,
        session_id=sess.id, person=sess.auditor_name, emp_id=sess.emp_id,
        details="Released the browser holding the session; drafts unchanged.")
    db.commit()
    return {"released": True, "session_id": session_id}


class ReissueSession(BaseModel):
    reissued_by: str = ""


@router.post("/sessions/{session_id}/reissue")
def reissue_session(session_id: int, payload: ReissueSession, db: Session = Depends(get_db)):
    """New access code for this session; the old one dies. See the PracticeLab twin."""
    from services.audit_allocation import new_token
    from services.session_tokens import unique_token
    sess = db.query(AuditSession).filter(AuditSession.id == session_id).first()
    if not sess:
        raise HTTPException(404, "Session not found")
    old = sess.token
    sess.token = unique_token(db, new_token, "audit_sessions", "token")
    sess.active_device = None
    sess.last_seen_at = None
    session_events.record(
        db, "auditor", sess.batch_id, "reissue", actor=payload.reissued_by,
        session_id=sess.id, person=sess.auditor_name, emp_id=sess.emp_id,
        details=f"New access code issued; the old code {old} no longer works. Work unchanged.")
    db.commit()
    return {"session_id": session_id, "old_token": old, "token": sess.token}


@router.post("/sessions/{session_id}/submit")
def submit_session(session_id: int, payload: SubmitSession, db: Session = Depends(get_db)):
    """
    Score every chart and close the session.

    Section verdicts are required before submission. That is what turns a blank
    chart into an explicit claim — "I reviewed the diagnoses and found nothing"
    — rather than an absence, and an absence cannot be scored.
    """
    sess = db.query(AuditSession).filter(AuditSession.id == session_id).first()
    if not sess:
        raise HTTPException(404, "Session not found")
    if sess.status == "submitted":
        raise HTTPException(400, "This session has already been submitted")
    assert_batch_open(db, sess.batch_id, "submit an audit")
    # Only the browser holding the session submits it (see the PracticeLab twin).
    session_claim.check(sess.active_device, sess.last_seen_at, payload.device)

    assignments = {a.chart_id: a for a in db.query(AuditAssignment).filter(
        AuditAssignment.batch_id == sess.batch_id,
        AuditAssignment.cycle_id == sess.cycle_id,
        _assignment_owner_filter(sess)).all()}

    work_by_chart = {w.chart_id: w for w in payload.charts}
    # AuditAssignment has no relationship to Chart, so the rows are fetched
    # here rather than one per chart inside the loop.
    charts_by_id = {c.id: c for c in db.query(Chart).filter(
        Chart.id.in_(list(assignments))).all()} if assignments else {}

    incomplete = []
    for chart_id in assignments:
        work = work_by_chart.get(chart_id)
        verdicts = (work.section_verdicts if work else {}) or {}
        # Per chart, not per specialty: a section the panel never drew cannot
        # be required, or an E/M batch with one preventive chart in it could
        # not be submitted at all.
        required = sections_for_chart(db, charts_by_id.get(chart_id),
                                      sess.specialty)
        missing = [s for s in required if verdicts.get(s) not in VERDICTS]
        if missing:
            incomplete.append({"chart_id": chart_id, "missing_sections": missing})
    if incomplete:
        raise HTTPException(400, {
            "message": "Every section needs a verdict before you can submit",
            "charts": incomplete,
        })

    # "Needs changes" is a claim, and a claim with nothing behind it is not a
    # finding — it scored as though the auditor had said nothing while reading
    # as though they had found something.
    empty_verdicts = []
    for chart_id in assignments:
        work = work_by_chart.get(chart_id)
        verdicts = (work.section_verdicts if work else {}) or {}
        sections = {f.section for f in (work.findings if work else [])}
        required = sections_for_chart(db, charts_by_id.get(chart_id),
                                      sess.specialty)
        bare = [s for s in required
                if verdicts.get(s) == "needs_changes" and s not in sections]
        if bare:
            empty_verdicts.append({"chart_id": chart_id, "sections": bare})
    if empty_verdicts:
        raise HTTPException(400, {
            "message": "A section marked as needing changes must say what is wrong",
            "charts": empty_verdicts,
        })

    # A half-filled finding cannot be matched against anything, so it would
    # score as an over-call — punishing the auditor for an unfinished row
    # rather than for a wrong judgement.
    unfinished = []
    for chart_id in assignments:
        work = work_by_chart.get(chart_id)
        for f in (work.findings if work else []):
            if _finding_gap(f, sess.specialty):
                unfinished.append({"chart_id": chart_id, "section": f.section,
                                   "action": f.action, "problem": _finding_gap(f, sess.specialty)})
    if unfinished:
        raise HTTPException(400, {
            "message": "Some findings are incomplete",
            "findings": unfinished,
        })

    # A raised query with nothing written is not reviewable — the text IS the
    # query, exactly as on the coder form.
    if sess.specialty in QUERY_SPECIALTIES:
        blank = [w.chart_id for w in payload.charts
                 if w.query_flag and not (w.query_text or "").strip()]
        if blank:
            raise HTTPException(400, {
                "message": "Write your query before submitting",
                "charts": [{"chart_id": c} for c in blank],
            })

    cfg = scoring_config(db)
    emp_id = _emp_id(db, sess)
    chart_scores = []

    for chart_id, assignment in assignments.items():
        work = work_by_chart.get(chart_id)
        if work is not None:
            _upsert_draft(db, session_id, work)
        findings = [f.model_dump() for f in (work.findings if work else [])]
        score = score_chart(
            assignment.ground_truth or [], findings, cfg,
            query_expected=assignment.query_expected,
            query_flagged=bool(work.query_flag) if work else False,
            # Review scoring needs the claim: the denominator is every code
            # line the auditor had to judge, not just the ones with an error.
            claim=assignment.claim or {},
            poa_applies="poa" in _poa_fields(sess.specialty))
        chart_scores.append(score)
        db.add(_result_row(sess, assignment, score, findings, emp_id))

    session_score = score_session(chart_scores, cfg)
    sess.status = "submitted"
    sess.submitted_at = datetime.utcnow()
    db.commit()

    return {
        "submitted": True,
        "show_results": _shows(db, sess),
        # The configured pass line, so the screen never hard-codes one.
        "pass_threshold": cfg.pass_threshold,
        **dict(zip(("summary", "results"), _for_auditor(
            db, sess, _session_summary(session_score), _auditor_results(db, sess)))),
    }


def _finding_gap(f: Finding, specialty: Optional[Specialty] = None) -> Optional[str]:
    """What is missing from a half-written finding, or None if it is usable."""
    if f.action == "Add":
        if not (f.correct_value or "").strip():
            return "no code given to add"
        if specialty == Specialty.IP_DRG and f.section in {"PDx", "SDx"} \
                and not (f.poa or "").strip():
            return "no POA given for diagnosis to add"
    elif f.action == "Delete":
        if f.line is None and not (f.claim_value or "").strip():
            return "nothing identified to delete"
    elif f.action == "Revise":
        if f.line is None and f.section not in {"PDx", "MDM"}:
            return "no line identified to revise"
        if not (f.correct_value or "").strip():
            return "no corrected value given"
    else:
        return f"unknown action {f.action!r}"
    return None


def _emp_id(db: Session, sess: AuditSession) -> Optional[str]:
    if sess.emp_id:
        return sess.emp_id
    row = (db.query(AuditBatchAuditor)
           .filter(AuditBatchAuditor.batch_id == sess.batch_id,
                   AuditBatchAuditor.auditor_name == sess.auditor_name).first())
    return row.emp_id if row else None


def _assignment_owner_filter(sess: AuditSession):
    if sess.emp_id:
        return or_(
            AuditAssignment.emp_id == sess.emp_id,
            (AuditAssignment.emp_id.is_(None)
             & (AuditAssignment.auditor_name == sess.auditor_name)),
        )
    return AuditAssignment.auditor_name == sess.auditor_name



def _poa_fields(specialty) -> set:
    """
    Whether POA is judged at all for this specialty, from the one place that
    decides a form's shape rather than a second list to keep in step.
    """
    fields = fields_for(specialty) or {}
    return {f for spec in fields.values() for f in (spec or [])}

def _result_row(sess, assignment, score, findings, emp_id) -> AuditResult:
    return AuditResult(
        session_id=sess.id, assignment_id=assignment.id,
        chart_id=assignment.chart_id, batch_id=sess.batch_id,
        auditor_name=sess.auditor_name, emp_id=emp_id,
        specialty=sess.specialty, is_clean=score.is_clean,
        add_planted=score.add_planted, add_found=score.add_found,
        add_accuracy=score.add_accuracy,
        revise_planted=score.revise_planted, revise_found=score.revise_found,
        revise_accuracy=score.revise_accuracy,
        delete_planted=score.delete_planted, delete_found=score.delete_found,
        delete_accuracy=score.delete_accuracy,
        over_calls=score.over_calls, over_call_tier=score.over_call_tier,
        over_call_deduction=score.over_call_deduction,
        query_expected=score.query_expected, query_flagged=score.query_flagged,
        query_correct=score.query_correct, query_deduction=score.query_deduction,
        detected_not_corrected=score.detected_not_corrected,
        drg_impacting_planted=score.drg_impacting_planted,
        drg_impacting_found=score.drg_impacting_found,
        audit_accuracy=score.audit_accuracy,
        review_total=score.review_total, review_correct=score.review_correct,
        review_score=score.review_score, review_sections=score.review_sections,
        review_attributes=score.review_attributes,
        findings=findings,
        # Matched plantings AND the over-calls, in one list. Over-call entries
        # carry no "planting" key, which is how every reader tells them apart —
        # see the guard in the detection analytics.
        feedback=score.matched + [{"outcome": "over_call", "finding": f}
                                  for f in score.over_called],
    )


def _session_summary(s) -> dict:
    """
    Two bases here, and both are labelled on purpose.

    Audit accuracy AVERAGES chart scores — each chart is one unit of work.
    Component accuracies POOL findings over plantings, because averaging rates
    would let a chart with one planting count as much as a chart with six.
    """
    return {
        "charts": s.charts,
        "audit_accuracy": s.audit_accuracy,
        "audit_accuracy_basis": "average of chart scores",
        "clean_charts": s.clean_charts,
        "opportunity_charts": s.opportunity_charts,
        "clean_accuracy": s.clean_accuracy,
        "opportunity_accuracy": s.opportunity_accuracy,
        "add_accuracy": s.add_accuracy, "add_found": s.add_found,
        "add_planted": s.add_planted,
        "revise_accuracy": s.revise_accuracy, "revise_found": s.revise_found,
        "revise_planted": s.revise_planted,
        "delete_accuracy": s.delete_accuracy, "delete_found": s.delete_found,
        "delete_planted": s.delete_planted,
        "component_basis": "pooled findings over errors introduced",
        "drg_accuracy": s.drg_accuracy,
        "drg_impacting_found": s.drg_impacting_found,
        "drg_impacting_planted": s.drg_impacting_planted,
        "query_accuracy": s.query_accuracy, "query_charts": s.query_charts,
        "query_correct": s.query_correct,
        "over_calls": s.over_calls,
        "detected_not_corrected": s.detected_not_corrected,
        "opportunities": s.opportunities,
        # The blended figure the verdict is decided on, and the half the
        # dashboard leads with. Both were computed and then dropped here, so
        # the auditor's own results and the trainer review screen showed only
        # the detection metrics this module has moved past.
        "audit_score": s.audit_score,
        "review_score": s.review_score,
        "review_total": s.review_total,
        "review_correct": s.review_correct,
        "review_basis": "pooled code lines and POA judged correctly",
        "sections": s.review_sections,
        "attributes": s.review_attributes,
        "pass_fail": s.pass_fail,
        "verdict_withheld_reason": s.verdict_withheld_reason,
    }


# ── what the auditor may see of their own results ─────────────────────────────

_DPO_KEYS = ("review_score", "review_total", "review_correct", "review_basis",
             "sections", "attributes")


def _dpo_shown(db: Session, sess: AuditSession) -> bool:
    """The batch's DPO switch — PracticeLab's use_dpo, for auditors (2026-12)."""
    b = db.query(AuditBatch).filter(AuditBatch.id == sess.batch_id).first()
    return bool(getattr(b, "use_dpo", False))


def _for_auditor(db: Session, sess: AuditSession, summary: Optional[dict], results: list):
    """
    Nothing until the trainer releases results — the summary included, which
    the submit response used to send regardless — and no Accuracy (DPO) unless
    the batch shows it. The trainer's own views are unaffected.
    """
    if not _shows(db, sess):
        return None, []
    if not _dpo_shown(db, sess):
        if summary:
            summary = {k: v for k, v in summary.items() if k not in _DPO_KEYS}
        results = [{k: v for k, v in r.items() if k not in _DPO_KEYS} for r in results]
    return summary, results


def _typed(draft) -> dict:
    """The text an auditor typed on a chart: their query and their notes."""
    if draft is None:
        return {"flagged": False, "query_flag": False, "query_text": "", "auditor_notes": ""}
    return {"flagged": bool(getattr(draft, "flagged", False)), "query_flag": bool(draft.query_flag),
            "query_text": (draft.query_text or "").strip(), "auditor_notes": (draft.auditor_notes or "").strip()}


def _auditor_results(db: Session, sess: AuditSession) -> list[dict]:
    """
    What the auditor sees back.

    Their score and their findings — never the chart's construction. No
    "clean", no "opportunity", no source, no planting count on a chart they got
    right. That vocabulary is trainer-side only.
    """
    from services.audit_scoring import blended_score
    cfg = scoring_config(db)
    rows = (db.query(AuditResult, Chart)
            .join(Chart, Chart.id == AuditResult.chart_id)
            .filter(AuditResult.session_id == sess.id)
            .order_by(Chart.chart_number).all())
    from services.audit_review import build_audit_review
    from services.practice_review import describe_review
    claims = {x.chart_id: (x.claim or {}) for x in db.query(AuditAssignment).filter(
        AuditAssignment.batch_id == sess.batch_id, AuditAssignment.cycle_id == sess.cycle_id,
        _assignment_owner_filter(sess)).all()}
    drafts = {d.chart_id: d for d in db.query(AuditChartDraft)
              .filter(AuditChartDraft.session_id == sess.id).all()}
    out = [{
        "chart_id": r.chart_id, "chart_number": c.chart_number,
        # The chart's Audit Score — the figure the verdict is decided on.
        # audit_accuracy beside it is only the detection half.
        "audit_score": blended_score(r.audit_accuracy, r.review_score, cfg),
        "audit_accuracy": r.audit_accuracy,
        # Accuracy (DPO) for the chart — the auditor's counterpart of the
        # coder's, pooled code lines + POA (2026-12).
        "review_score": r.review_score,
        "review_correct": r.review_correct, "review_total": r.review_total,
        "add_accuracy": r.add_accuracy,
        "revise_accuracy": r.revise_accuracy,
        "delete_accuracy": r.delete_accuracy,
        # Trimmed to the auditor-safe fields: a raw planting also carries its
        # origin and the coder count behind an observed error (trainer-only).
        "missed": [{k: m["planting"].get(k) for k in _AUDITOR_LINE_FIELDS}
                   for m in (r.feedback or []) if m.get("outcome") == "missed"],
        "detected_not_corrected": [{k: m["planting"].get(k) for k in _AUDITOR_LINE_FIELDS}
                                   for m in (r.feedback or [])
                                   if m.get("outcome") == "detected_not_corrected"],
        "over_calls": r.over_calls,
        "query_correct": r.query_correct,
        "lines": _auditor_lines(r.feedback or []),
        # Every line of the chart, classified as the coder's review is, so the
        # auditor's results screen and export are the coder's (2026-12).
        "review": build_audit_review(claims.get(r.chart_id) or {}, r.feedback or []),
        # What the auditor typed while auditing travels with their result.
        **_typed(drafts.get(r.chart_id)),
    } for r, c in rows]
    describe_review(db, out)
    return out


# What the auditor may see per line once the work is in: what they MISSED,
# what they corrected WRONGLY, and what they changed that needed no change —
# each with the right answer, because a score without the line behind it
# teaches nothing (backlog B-001). Lines they got right are not listed: a list
# of correct finds would print how many errors the chart carried, which on a
# chart they handled perfectly is the planting count the auditor never sees.
_AUDITOR_LINE_FIELDS = ("action", "section", "field", "line", "claim_value",
                        "correct_value", "pcs_character")


def _auditor_lines(feedback: list) -> list:
    out = []
    for m in feedback:
        kind = m.get("outcome")
        if kind in ("missed", "detected_not_corrected"):
            src = m.get("planting") or {}
        elif kind == "over_call":
            src = m.get("finding") or {}
        else:
            continue
        # Copied field by field: a planting also carries its origin and the
        # coder count behind an observed error, which are trainer vocabulary.
        row = {k: src.get(k) for k in _AUDITOR_LINE_FIELDS if k in src}
        row["outcome"] = kind
        if kind == "detected_not_corrected":
            row["auditor_value"] = (m.get("finding") or {}).get("correct_value")
        out.append(row)
    return out


# ── trainer-facing ───────────────────────────────────────────────────────────

@router.get("/sessions/{session_id}/review")
def review_session(session_id: int, db: Session = Depends(get_db)):
    """
    The trainer's view: everything the auditor saw, everything they recorded,
    and everything that was planted — including the chart types, which is the
    one place that vocabulary belongs.
    """
    sess = db.query(AuditSession).filter(AuditSession.id == session_id).first()
    if not sess:
        raise HTTPException(404, "Session not found")

    results = (db.query(AuditResult, Chart)
               .join(Chart, Chart.id == AuditResult.chart_id)
               .filter(AuditResult.session_id == session_id)
               .order_by(Chart.chart_number).all())
    assignments = {a.chart_id: a for a in db.query(AuditAssignment).filter(
        AuditAssignment.batch_id == sess.batch_id,
        AuditAssignment.cycle_id == sess.cycle_id,
        _assignment_owner_filter(sess)).all()}
    drafts = {d.chart_id: d for d in db.query(AuditChartDraft)
              .filter(AuditChartDraft.session_id == session_id).all()}

    from services.audit_scoring import blended_score
    cfg = scoring_config(db)
    charts = []
    for r, c in results:
        a = assignments.get(r.chart_id)
        d = drafts.get(r.chart_id)
        charts.append({
            "chart_id": r.chart_id, "chart_number": c.chart_number,
            "chart_type": "clean" if r.is_clean else "opportunity",
            # The figure the auditor themselves is shown for this chart, so a
            # trainer and an auditor never read two numbers for one chart.
            "audit_score": blended_score(r.audit_accuracy, r.review_score, cfg),
            "review_score": r.review_score,
            "review_correct": r.review_correct, "review_total": r.review_total,
            "source": a.source.value if a else None,
            "audit_accuracy": r.audit_accuracy,
            "add_planted": r.add_planted, "add_found": r.add_found,
            "add_accuracy": r.add_accuracy,
            "revise_planted": r.revise_planted, "revise_found": r.revise_found,
            "revise_accuracy": r.revise_accuracy,
            "delete_planted": r.delete_planted, "delete_found": r.delete_found,
            "delete_accuracy": r.delete_accuracy,
            "over_calls": r.over_calls, "over_call_tier": r.over_call_tier,
            "over_call_deduction": r.over_call_deduction,
            "detected_not_corrected": r.detected_not_corrected,
            "drg_impacting_planted": r.drg_impacting_planted,
            "drg_impacting_found": r.drg_impacting_found,
            "query_expected": r.query_expected, "query_flagged": r.query_flagged,
            "query_correct": r.query_correct,
            "query_text": d.query_text if d else None,
            "auditor_notes": d.auditor_notes if d else None,
            "flagged": bool(d.flagged) if d else False,
            "section_verdicts": (d.section_verdicts if d else {}) or {},
            "ground_truth": (a.ground_truth if a else []) or [],
            "findings": r.findings or [],
            "outcomes": r.feedback or [],
            "claim": (a.claim if a else {}) or {},
        })

    scores = [_score_from_row(r) for r, _c in results]
    return {
        "session_id": sess.id, "auditor_name": sess.auditor_name,
        "emp_id": sess.emp_id, "specialty": sess.specialty.value,
        "status": sess.status,
        "submitted_at": sess.submitted_at.isoformat() if sess.submitted_at else None,
        "summary": _session_summary(score_session(scores, scoring_config(db))),
        "pass_threshold": scoring_config(db).pass_threshold,
        "charts": charts,
    }


def _score_from_row(r: AuditResult):
    """Rebuild a ChartScore from a stored result so the roll-up has one code path."""
    from services.audit_scoring import ChartScore
    s = ChartScore(is_clean=bool(r.is_clean))
    s.add_planted, s.add_found, s.add_accuracy = r.add_planted, r.add_found, r.add_accuracy
    s.revise_planted, s.revise_found, s.revise_accuracy = (
        r.revise_planted, r.revise_found, r.revise_accuracy)
    s.delete_planted, s.delete_found, s.delete_accuracy = (
        r.delete_planted, r.delete_found, r.delete_accuracy)
    s.over_calls, s.over_call_tier = r.over_calls, r.over_call_tier
    s.over_call_deduction = r.over_call_deduction or 0.0
    s.query_expected, s.query_flagged = r.query_expected, r.query_flagged
    s.query_correct, s.query_deduction = r.query_correct, r.query_deduction or 0.0
    s.detected_not_corrected = r.detected_not_corrected
    s.drg_impacting_planted = r.drg_impacting_planted
    s.drg_impacting_found = r.drg_impacting_found
    s.audit_accuracy = r.audit_accuracy
    # Review scoring, restored from the columns it was stored in. Leaving these
    # out loses the Review Score and changes the blended Audit Score shown in
    # trainer review.
    s.review_total = r.review_total or 0
    s.review_correct = r.review_correct or 0
    s.review_score = r.review_score
    s.review_sections = r.review_sections or {}
    s.review_attributes = r.review_attributes or {}
    return s


# ── exports for one session (2026-12) ─────────────────────────────────────────

def _session_charts(db: Session, sess: AuditSession) -> list[dict]:
    from services.audit_review import build_audit_review
    from services.audit_scoring import blended_score
    cfg = scoring_config(db)
    claims = {x.chart_id: (x.claim or {}) for x in db.query(AuditAssignment).filter(
        AuditAssignment.batch_id == sess.batch_id, AuditAssignment.cycle_id == sess.cycle_id,
        _assignment_owner_filter(sess)).all()}
    rows = (db.query(AuditResult, Chart)
            .join(Chart, Chart.id == AuditResult.chart_id)
            .filter(AuditResult.session_id == sess.id)
            .order_by(Chart.chart_number).all())
    drafts = {d.chart_id: d for d in db.query(AuditChartDraft)
              .filter(AuditChartDraft.session_id == sess.id).all()}
    return [{
        **_typed(drafts.get(r.chart_id)),
        "chart_number": c.chart_number, "is_clean": bool(r.is_clean),
        "audit_score": blended_score(r.audit_accuracy, r.review_score, cfg),
        "audit_accuracy": r.audit_accuracy, "review_score": r.review_score,
        "outcomes": (r.feedback or []),
        "review": build_audit_review(claims.get(r.chart_id) or {}, r.feedback or []),
    } for r, c in rows]


def _review_xlsx(db: Session, sess: AuditSession, trainer: bool):
    import io
    from fastapi.responses import StreamingResponse
    from services.audit_export import export_session_review
    from services.download_headers import content_disposition
    if sess.status != "submitted":
        raise HTTPException(400, "This session has not been submitted yet")
    header = {"auditor_name": sess.auditor_name,
              "pass_threshold": scoring_config(db).pass_threshold}
    from services.practice_review import describe_review
    charts = _session_charts(db, sess)
    describe_review(db, charts)
    data = export_session_review(header, charts, trainer=trainer,
                                 show_dpo=trainer or _dpo_shown(db, sess))
    safe = "".join(ch if ch.isalnum() else "_" for ch in (sess.auditor_name or "auditor"))
    return StreamingResponse(
        io.BytesIO(data),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=content_disposition(f"AuditReview_{safe}.xlsx", "AuditReview.xlsx"))


@router.get("/sessions/by-token/{token}/review/export")
def export_review_auditor(token: str, db: Session = Depends(get_db)):
    """
    The auditor's own workbook — refused until results are released, as their
    results screen is, and carrying only what that screen shows.
    """
    sess = db.query(AuditSession).filter(AuditSession.token == token.strip()).first()
    if not sess:
        raise HTTPException(404, "Access code not recognised")
    assert_view_open(sess.status, _view_start(db, sess))
    if not _shows(db, sess):
        raise HTTPException(403, "Results for this session have not been released")
    return _review_xlsx(db, sess, trainer=False)


@router.get("/sessions/{session_id}/review/export")
def export_review_trainer(session_id: int, db: Session = Depends(get_db)):
    """The trainer's line-by-line workbook for one audit session."""
    sess = db.query(AuditSession).filter(AuditSession.id == session_id).first()
    if not sess:
        raise HTTPException(404, "Session not found")
    return _review_xlsx(db, sess, trainer=True)


@router.get("/sessions/{session_id}/report.pdf")
def session_report_pdf(session_id: int, db: Session = Depends(get_db)):
    """
    One audit session as a PDF — the counterpart of PracticeLab's per-session
    coder report. Same layout and verdict scale as the auditor report.
    """
    import io
    from fastapi.responses import StreamingResponse
    from services.download_headers import content_disposition
    from services.pdf_report_service import generate_audit_auditor_report_pdf
    sess = db.query(AuditSession).filter(AuditSession.id == session_id).first()
    if not sess:
        raise HTTPException(404, "Session not found")
    rows = db.query(AuditResult).filter(AuditResult.session_id == session_id).all()
    if not rows:
        raise HTTPException(404, "No scored charts in this session")
    cfg = scoring_config(db)
    s = _session_summary(score_session([_score_from_row(r) for r in rows], cfg))
    # The report reads the analytics overview's shape; a session summary is
    # flat, so lift it into that shape rather than teach the report a second.
    overview = {**s, "pass_threshold": cfg.pass_threshold,
                "drg_found": s.get("drg_impacting_found"), "drg_planted": s.get("drg_impacting_planted")}
    for k in ("add", "revise", "delete"):
        overview[k] = {"accuracy": s.get(f"{k}_accuracy"), "found": s.get(f"{k}_found"),
                       "planted": s.get(f"{k}_planted")}
    from services.audit_insights import missed_codes
    from routers.auditor_pkg.analytics import overview as batch_overview, topics as batch_topics
    # The analytics auditor key: "emp_id||name" when there is an id.
    key = f"{sess.emp_id}||{sess.auditor_name}" if sess.emp_id else sess.auditor_name
    pdf = generate_audit_auditor_report_pdf({
        "auditor": {"auditor_name": sess.auditor_name, "emp_id": sess.emp_id},
        "overview": overview, "specialty": sess.specialty.value,
        # The batch as the benchmark: the auditors who met the same charts.
        "team": batch_overview(batch_id=sess.batch_id, specialty=None, auditor=None,
                               from_date=None, to_date=None, db=db),
        "topics": batch_topics(batch_id=sess.batch_id, specialty=None, auditor=key,
                               from_date=None, to_date=None, limit=200, db=db)["topics"],
        "missed_codes": missed_codes(db, rows),
    })
    safe = "".join(ch if ch.isalnum() else "_" for ch in (sess.auditor_name or "auditor"))
    return StreamingResponse(io.BytesIO(pdf), media_type="application/pdf",
                             headers=content_disposition(f"AuditSession_{safe}.pdf", "AuditSession.pdf"))
