"""
In-browser practice session endpoints.
Handles token generation, session start, per-chart save, submit, and
trainer-facing submission review.
"""
import json
import random
import string
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from database import get_db
from models import (
    Chart, AnswerKey, Batch, BatchCoder, BatchChart,
    BatchAllocationCycle, GradingResult,
    GradingFeedback, ScoringConfig, Specialty, PassFail,
)
from services.grading_engine import (
    grade_ip, grade_op, cfg_from_db,
    IPAnswerKey, OPAnswerKey, IPSubmission, OPSubmission,
    DEFAULT_IP_CFG, DEFAULT_OP_CFG, DEFAULT_EDSP_CFG, norm_units, _half_up,
)
from .em_grading import _LEVEL_ORDER, derive_mdm_level, em_code_to_level, normalise_cpts
from services import session_claim, session_events, results_release
from services.session_view_window import assert_view_open
from .shared import _is_ip, _is_ed, MASTER_PASSPHRASE, assert_batch_open
from .em_grading import _is_em
from .chart_grading import _grade_chart_for_sp, drg_decision_for, apply_drg_decision

router = APIRouter()


# ── helpers ──────────────────────────────────────────────────────────────────

def _gen_token() -> str:
    prefix = "PRC"
    part1 = "".join(random.choices(string.ascii_uppercase, k=4))
    part2 = "".join(random.choices(string.digits, k=4))
    return f"{prefix}-{part1}{part2}"



class GeneratePracticeTokens(BaseModel):
    batch_id: int
    cycle_id: Optional[int] = None
    show_results_to_coder: bool = False


class ChartCodeEntry(BaseModel):
    chart_id: int
    # IP / OP fields
    pdx_code: Optional[str] = None
    pdx_poa: Optional[str] = None
    sdx: list[dict] = []
    pcs: list[dict] = []
    cpt: list[dict] = []
    # ED Single Path — facility + professional E/M levels coded together
    facility_level: Optional[str] = None
    profee_level: Optional[str] = None
    # E&D fields
    ed_review: Optional[str] = None
    ed_research: Optional[str] = None
    ed_resolution: Optional[str] = None
    ed_rationale: Optional[str] = None
    # E/M MDM fields (stored as JSON blob)
    em_data: Optional[dict] = None
    # common
    flagged: bool = False
    coder_notes: Optional[str] = None
    # Inpatient only: the coder is saying this chart cannot be coded as
    # documented and needs a physician query. The query text lives in
    # coder_notes, which the form makes mandatory once this is set.
    query_flag: bool = False


class SaveChartDraft(BaseModel):
    entries: list[ChartCodeEntry]
    # Which browser is saving. Optional, so an older client keeps working.
    device: str = ""


class SubmitPracticeSession(BaseModel):
    entries: list[ChartCodeEntry]
    device: str = ""


def _em_scoring_cfg(db):
    """
    The E/M scoring config — one row for E/M and ED Profee alike — falling
    back to defaults. The ONE loader: submit and every re-grade read it, so a
    chart cannot be graded on two configs.

    Extra-code points and cap come from the INPATIENT settings (user,
    2026-12): one rule for an extra code everywhere it applies, set in one
    place. The E/M row's own over-coding switch still turns it off for E/M.
    """
    from sqlalchemy import text
    row = db.execute(text(
        "SELECT line1_weight, line2_weight, em_level_weight, cpt_weight, dx_weight, "
        "copa_weight, dr_weight, risk_weight, pass_threshold, overcoding_penalty "
        "FROM em_scoring_configs WHERE id=1"
    )).fetchone()
    if not row:
        cfg = {"line1_weight": 70.0, "line2_weight": 30.0,
               "em_level_weight": 23.33, "cpt_weight": 23.33, "dx_weight": 23.34,
               "copa_weight": 10.0, "dr_weight": 10.0, "risk_weight": 10.0,
               "pass_threshold": 80.0, "overcoding_penalty": True}
    else:
        cfg = {"line1_weight": row[0], "line2_weight": row[1],
               "em_level_weight": row[2], "cpt_weight": row[3], "dx_weight": row[4],
               "copa_weight": row[5], "dr_weight": row[6], "risk_weight": row[7],
               "pass_threshold": row[8], "overcoding_penalty": bool(row[9])}
    ip = db.query(ScoringConfig).filter(ScoringConfig.specialty_type == "IP").first()
    pts = getattr(ip, "extra_code_points", None)
    cap = getattr(ip, "extra_code_cap", None)
    cfg["extra_code_points"] = 1.0 if pts is None else float(pts)
    cfg["extra_code_cap"] = 2.0 if cap is None else float(cap)
    return cfg


def _em_submission_dict(em_data: dict) -> dict:
    """
    Build the grader's submission dict from the coder form's em_data blob.

    The form stores diagnoses as em_dx and procedures as em_cpt, but
    grade_em_chart reads the answer-key field names (sub_dx_codes /
    sub_procedure_cpts). Without this bridge both arrive empty and the coder
    silently loses the whole Dx + CPT weight.
    """
    em = em_data or {}
    sub = {f"sub_{k}": v for k, v in em.items()}
    sub["sub_dx_codes"] = [(d or {}).get("code", "") for d in (em.get("em_dx") or [])]
    # Emitted as dicts so diagnosis pointers survive — ED Profee and office E/M
    # bill on a CMS-1500, where each procedure line points at the diagnoses
    # justifying it. normalise_cpts() on the grading side accepts both this and
    # the legacy "code:modifier" string form.
    cpts = []
    for c in (em.get("em_cpt") or []):
        code = ((c or {}).get("code") or "").strip()
        if not code:
            continue
        line = {
            "code": code,
            "modifier": ((c or {}).get("modifier") or "").strip(),
            "pointers": [str(p).strip() for p in ((c or {}).get("pointers") or []) if str(p).strip()],
        }
        raw_units = str((c or {}).get("units") or "").strip()
        if raw_units:
            line["units"] = norm_units(raw_units)
        cpts.append(line)
    sub["sub_procedure_cpts"] = cpts
    return sub


def _em_result_mirror(entry):
    em = entry.em_data or {}
    sub = _em_submission_dict(em)
    dx_rows = [{"code": c} for c in sub.get("sub_dx_codes", []) if c]
    cpt_rows = sub.get("sub_procedure_cpts", [])
    return dx_rows, cpt_rows


def _em_answer_key(db, chart_id: int):
    """
    Fetch an E/M answer key keyed by real column name.

    .mappings() rather than a positional zip: _add_col appends columns at the
    END of the table, so any hand-maintained ordering silently drifts as
    migrations land.
    """
    from sqlalchemy import text
    row = db.execute(text(
        "SELECT * FROM em_answer_keys WHERE chart_id=:c"
    ), {"c": chart_id}).mappings().first()
    return dict(row) if row else None


def _grade_em_entry(db, chart_id: int, em_data):
    """
    Grade one E/M chart exactly as a re-grade does, or None when it has no key.

    One place for both re-grade paths — one session, and every session after a
    key edit — so the two cannot drift. Returns (result_kwargs, feedback_items)
    for _upsert_practice_result.
    """
    from .em_grading import grade_em_chart, dpo_result_fields
    em_ak = _em_answer_key(db, chart_id)
    if not em_ak:
        return None
    em_cfg = _em_scoring_cfg(db)
    scoring = grade_em_chart(em_ak, _em_submission_dict(em_data),
                             em_cfg, em_cfg["overcoding_penalty"])
    # The grader's own total: a hand-rolled sum of components dropped TIME.
    # A whole number, half-up: total_score is an INTEGER column, so PostgreSQL
    # rounded 89.6 to 90 on write while PASS/FAIL was decided on 89.6, and a
    # re-score compared the stored 90 with 89.6 and never settled.
    total = _half_up(scoring["total_score"])
    result_kwargs = {
        "weighted_score": total,
        "pass_fail": "PASS" if total >= em_cfg["pass_threshold"] else "FAIL",
        "drg_flag": False,
        # Stored as submit stores them, or a re-graded result keeps its score
        # but loses the key's codes from the review.
        "em_dx_ak": [{"code": c} for c in json.loads(em_ak.get("dx_codes") or "[]") if c],
        "em_cpt_ak": normalise_cpts(em_ak.get("procedure_cpts", "[]")),
        **dpo_result_fields(scoring.get("dpo")),
        "code_errors": scoring.get("code_errors") or [],
    }
    return result_kwargs, _em_feedback_items(scoring, em_ak, em_data or {}, em_cfg)


def _em_feedback_items(scoring: dict, ak: dict, em: dict, cfg: dict) -> list:
    """Per-chart E/M feedback rows. Shared by submit and re-grade."""
    items = []
    if scoring.get("method_mismatch"):
        items.append({
            "section": "Reasoning Accuracy",
            "issue": f"Levelling method — key used {scoring.get('ak_level_method', '')}, "
                     f"coder used {scoring.get('sub_level_method', '')}; reasoning points not earned",
            "ak_code": scoring.get("ak_level_method", ""),
            "coder_code": scoring.get("sub_level_method", ""),
        })
    elif scoring.get("ak_level_method") == "TIME" and not scoring.get("time_ok"):
        items.append({
            "section": "Reasoning Accuracy",
            "issue": "Total time does not support the documented level",
            "ak_code": "", "coder_code": "",
        })
    if scoring.get("modifier_mismatch"):
        items.append({
            "section": "Coding Accuracy",
            "issue": f"E/M modifier mismatch — key {scoring.get('ak_em_modifier') or '(none)'}, "
                     f"coded {scoring.get('sub_em_modifier') or '(none)'}; 30% of the E/M level points lost",
            "ak_code": scoring.get("ak_em_modifier", ""),
            "coder_code": scoring.get("sub_em_modifier", ""),
        })
    if scoring.get("patient_type_mismatch"):
        items.append({
            "section": "Coding Accuracy",
            "issue": f"Patient Type mismatch — expected {scoring.get('ak_patient_type', '')}, "
                     f"submitted {scoring.get('sub_patient_type', '')}",
            "ak_code": scoring.get("ak_patient_type", ""),
            "coder_code": scoring.get("sub_patient_type", ""),
        })
    for pe in scoring.get("pointer_errors", []):
        items.append({
            "section": "Coding Accuracy",
            "issue": f"Dx pointers on CPT {pe['code']} — key {pe['ak']}, coded {pe['sub']}",
            "ak_code": pe["ak"], "coder_code": pe["sub"],
        })
    if scoring.get("critical_care_minutes_ok") is False:
        items.append({
            "section": "Reasoning Accuracy",
            "issue": f"Critical care time — key {scoring.get('ak_critical_care_minutes')} min, "
                     f"coded {scoring.get('sub_critical_care_minutes') or '(none)'} min",
            "ak_code": str(scoring.get("ak_critical_care_minutes") or ""),
            "coder_code": str(scoring.get("sub_critical_care_minutes") or ""),
        })
    for me in scoring.get("modifier_errors", []):
        items.append({
            "section": "Coding Accuracy",
            "issue": f"Modifier on CPT {me['code']} — key {me['ak']}, coded {me['sub']}; "
                     f"30% of this line's points lost",
            "ak_code": me["ak"], "coder_code": me["sub"],
        })
    for part, n_key, ded_key in (("Dx", "dx_extra", "dx_deduction"),
                                 ("CPT", "cpt_extra", "cpt_deduction")):
        n = scoring.get(n_key) or 0
        if n:
            ded = scoring.get(ded_key) or 0.0
            items.append({
                "section": "Coding Accuracy",
                "issue": (f"{n} extra {part} code{'s' if n != 1 else ''} beyond the key — "
                          + (f"-{ded:g} pts" if ded else "no deduction set")),
                "ak_code": "", "coder_code": "",
            })
    for ue in scoring.get("unit_errors", []):
        items.append({
            "section": "Coding Accuracy",
            "issue": f"Units on CPT {ue['code']} — key {ue['ak']}, coded {ue['sub']}",
            "ak_code": str(ue["ak"]), "coder_code": str(ue["sub"]),
        })
    items += [
        # The RENORMALISED weight, not the configured one. Weights redistribute
        # per chart — a chart with no procedures spreads the CPT weight across
        # the others — so the configured 23.3 printed as the denominator beside
        # a score of 35.0, which reads as broken arithmetic.
        {"section": "Coding Accuracy", "issue": f"E/M Level: {scoring.get('em_level_score', 0):.1f}/{(scoring.get('applied_weights') or {}).get('em_level', cfg['em_level_weight']):.1f} pts", "ak_code": ak.get("em_code", ""), "coder_code": em.get("em_code", "")},
        {"section": "Coding Accuracy", "issue": f"Dx: {scoring.get('dx_score', 0):.1f}/{(scoring.get('applied_weights') or {}).get('dx', 0.0):.1f} pts", "ak_code": "", "coder_code": ""},
    ]
    # No procedures on the key means no CPT line to score. The row read
    # "CPT: 0.0/0.0 pts", which looks like a component the coder lost rather
    # than one that does not apply.
    if not (scoring.get("applied_weights") or {}).get("cpt") and scoring.get("cpt_extra"):
        # The key has no procedures, so the part does not apply — but extra
        # lines still cost points, and the review reads them from this row.
        sub_cpts = normalise_cpts(_em_submission_dict(em).get("sub_procedure_cpts", []))
        items.append({
            "section": "Coding Accuracy",
            "issue": f"CPT: {scoring.get('cpt_score', 0):.1f} pts (none expected)",
            "ak_code": "[]", "coder_code": json.dumps(sub_cpts),
        })
    if (scoring.get("applied_weights") or {}).get("cpt"):
        ak_cpts = normalise_cpts(ak.get("procedure_cpts", "[]"))
        sub_cpts = normalise_cpts(_em_submission_dict(em).get("sub_procedure_cpts", []))
        items.append({
            "section": "Coding Accuracy",
            "issue": f"CPT: {scoring.get('cpt_score', 0):.1f}/{scoring['applied_weights']['cpt']:.1f} pts",
            "ak_code": json.dumps(ak_cpts), "coder_code": json.dumps(sub_cpts),
        })

    # The three MDM levels, ONLY where the chart is graded on them.
    #
    # A preventive visit, or one levelled by time, is not assessed on medical
    # decision making — applicable_weights gives it no COPA, Data Review or
    # Risk weight at all. Emitting the rows anyway put the key's stored default
    # ("Minimal") against the coder's derived default (also "Minimal"), which
    # matched every time. Analytics counted those as judgements and reported
    # 100% COPA / Data Review / Risk for a coder who had never been asked.
    if scoring.get("uses_mdm"):
        items += [
            {"section": "Reasoning Accuracy", "issue": f"COPA ({scoring.get('derived_copa_level', '')}) — {scoring.get('copa_element_score', 0):.1f} pts", "ak_code": ak.get("copa_level", ""), "coder_code": scoring.get("derived_copa_level", "")},
            {"section": "Reasoning Accuracy", "issue": f"Data Review ({scoring.get('derived_dr_level', '')}) — {scoring.get('dr_element_score', 0):.1f} pts", "ak_code": ak.get("dr_level", ""), "coder_code": scoring.get("derived_dr_level", "")},
            {"section": "Reasoning Accuracy", "issue": f"Risk ({scoring.get('derived_risk_level', '')}) — {scoring.get('risk_element_score', 0):.1f} pts", "ak_code": ak.get("risk_level", ""), "coder_code": scoring.get("derived_risk_level", "")},
        ]
    elif (scoring.get("ak_level_method") or "").upper() == "TIME":
        # Time-levelled charts DO have a reasoning component — it is the time
        # supporting the code — so say what it was worth rather than leaving
        # the section empty and looking like nothing was assessed.
        items.append({
            "section": "Reasoning Accuracy",
            "issue": f"Time supports the level — {scoring.get('reasoning_accuracy_total', 0):.1f} pts",
            "ak_code": str(ak.get("total_time") or ""),
            "coder_code": str(em.get("total_time") or ""),
        })
    return items


# ── Token generation (trainer) ────────────────────────────────────────────────

@router.post("/practice-sessions/generate-tokens")
def generate_practice_tokens(payload: GeneratePracticeTokens, db: Session = Depends(get_db)):
    """
    Generate one practice token per coder in a batch (for the latest cycle,
    or a specific cycle_id). Tokens are stored as rows in practice_sessions.
    Idempotent — existing tokens for the same batch/cycle are returned as-is.
    """
    batch = db.query(Batch).filter(Batch.id == payload.batch_id).first()
    if not batch:
        raise HTTPException(status_code=404, detail="Batch not found")

    # Determine cycle
    if payload.cycle_id:
        cycle = db.query(BatchAllocationCycle).filter(
            BatchAllocationCycle.id == payload.cycle_id,
            BatchAllocationCycle.batch_id == payload.batch_id,
        ).first()
        if not cycle:
            raise HTTPException(status_code=404, detail="Cycle not found")
    else:
        cycle = db.query(BatchAllocationCycle).filter(
            BatchAllocationCycle.batch_id == payload.batch_id
        ).order_by(BatchAllocationCycle.cycle_number.desc()).first()
        if not cycle:
            raise HTTPException(status_code=400, detail="No allocation cycle found — run allocation first")

    # Get coders from this cycle's assignments
    assignments = db.query(BatchChart).filter(
        BatchChart.batch_id == payload.batch_id,
        BatchChart.cycle_id == cycle.id,
    ).all()

    if not assignments:
        raise HTTPException(
            status_code=400,
            detail="No charts are assigned in this cycle. Run allocation first, then generate tokens."
        )

    coder_charts: dict[str, list[int]] = {}
    for a in assignments:
        coder_charts.setdefault(a.coder_name, []).append(a.chart_id)

    specialty_val = batch.specialty.value if hasattr(batch.specialty, 'value') else str(batch.specialty)

    from sqlalchemy import text
    import json
    from services.session_tokens import unique_tokens
    tokens = []
    try:
        # A fixed handful of statements whatever the batch size: one read of the
        # codes this cycle already has, one uniqueness check per 500 new codes,
        # and one multi-row INSERT per 200 sessions. One-per-coder lookups were
        # ~3 round trips each, which timed a 1,000-person batch out.
        have = {r[0]: r[1] for r in db.execute(text(
            "SELECT coder_name, token FROM practice_sessions WHERE batch_id=:b AND cycle_id=:c"
        ), {"b": payload.batch_id, "c": cycle.id}).fetchall()}
        fresh = [n for n in coder_charts if n not in have]
        new_tokens = dict(zip(fresh, unique_tokens(db, _gen_token, "practice_sessions", "token", len(fresh))))
        for coder_name in coder_charts:
            if coder_name in have:
                tokens.append({"coder_name": coder_name, "token": have[coder_name], "reused": True})
            else:
                tokens.append({"coder_name": coder_name, "token": new_tokens[coder_name], "reused": False})

        for i in range(0, len(fresh), 200):
            chunk = fresh[i:i + 200]
            rows, params = [], {"b": payload.batch_id, "c": cycle.id, "sp": specialty_val,
                                "sr": payload.show_results_to_coder}
            for j, name in enumerate(chunk):
                rows.append(f"(:b, :c, :n{j}, :sp, :t{j}, :ci{j}, :sr, 'pending', CURRENT_TIMESTAMP)")
                params.update({f"n{j}": name, f"t{j}": new_tokens[name],
                               f"ci{j}": json.dumps(coder_charts[name])})
            db.execute(text(
                "INSERT INTO practice_sessions (batch_id, cycle_id, coder_name, specialty, token, "
                "chart_ids, show_results_to_coder, status, created_at) VALUES " + ", ".join(rows)), params)

        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Session generation failed: {type(exc).__name__}: {exc}")

    return {"tokens": tokens, "batch_id": payload.batch_id, "cycle_id": cycle.id}


# ── Coder-facing: get session info by token ───────────────────────────────────

def _touch(db, session_id: int, device: str) -> None:
    """
    Saving a draft is the coder working, so it keeps their claim alive.

    Without this the claim would go stale after an hour of typing, because
    nothing but re-opening the session refreshed it.
    """
    from sqlalchemy import text
    if not device:
        return
    db.execute(text(
        "UPDATE practice_sessions SET last_seen_at=CURRENT_TIMESTAMP "
        "WHERE id=:s AND (active_device=:d OR active_device IS NULL)"),
        {"s": session_id, "d": device})


@router.get("/practice-sessions/by-token/{token}")
def get_practice_session(token: str, device: str = Query(default=""),
                         db: Session = Depends(get_db)):
    """
    Return session info for a coder — charts list, specialty, status.

    Also where the session is CLAIMED. The access code is the whole credential,
    so before this the same code opened on any number of machines at once. One
    device holds it; another is refused until the first goes quiet. See
    services/session_claim for why the claim expires rather than locking.
    """
    from sqlalchemy import text
    import json

    try:
        sess = db.execute(text(
            "SELECT id, batch_id, coder_name, specialty, chart_ids, "
            "show_results_to_coder, status, active_device, last_seen_at, submitted_at, "
            "(SELECT results_released_at FROM batches WHERE batches.id = practice_sessions.batch_id) "
            "FROM practice_sessions WHERE token=:t"
        ), {"t": token}).fetchone()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Session lookup failed: {type(exc).__name__}: {exc}")

    if not sess:
        raise HTTPException(status_code=404, detail="Practice session not found — check your access code")

    (sess_id, batch_id, coder_name, specialty, chart_ids_raw, on_submit, status,
     active_device, last_seen, submitted_at, released_at) = sess
    # Released on submit, or by the trainer later (services/results_release).
    show_results = results_release.visible(on_submit, released_at)
    # A submitted code opens for a few days, then not at all (session_view_window)
    # — counted from a later release, so it cannot close before results arrive.
    assert_view_open(status, results_release.view_start(on_submit, released_at, submitted_at))

    # A submitted session is a record to read, not work to hold, so it is not
    # claimed — two people looking at a finished result harm nothing, and
    # refusing would take a coder's own feedback away from them.
    if status != "submitted":
        holder = session_claim.check(active_device, last_seen, device)
        db.execute(text(
            "UPDATE practice_sessions SET active_device=:d, last_seen_at=CURRENT_TIMESTAMP "
            "WHERE id=:s"), {"d": holder, "s": sess_id})
        db.commit()

    if status == "submitted":
        # Check if results should be shown
        if show_results:
            results = _build_coder_results(sess_id, db)
            return {
                "session_id": sess_id, "status": "submitted",
                "coder_name": coder_name, "specialty": specialty,
                "show_results": True, "results": results,
            }
        return {"session_id": sess_id, "status": "submitted", "show_results": False,
                "coder_name": coder_name, "specialty": specialty}

    try:
        chart_ids = json.loads(chart_ids_raw) if isinstance(chart_ids_raw, str) else chart_ids_raw

        # Load chart details
        charts = []
        for cid in chart_ids:
            chart = db.query(Chart).filter(Chart.id == cid).first()
            if chart:
                charts.append({
                    "chart_id": chart.id,
                    "chart_number": chart.chart_number,
                    "specialty": chart.specialty.value if chart.specialty else specialty,
                    "category": chart.category or "",
                    # Difficulty is deliberately NOT sent. It exists so a
                    # trainer can match work to a coder's level; in front of the
                    # coder it either excuses a poor result or seeds doubt about
                    # a good one. Category and specialty stay — those describe
                    # the chart, not an expectation of the person coding it.
                })

        # Load any saved drafts for this session
        drafts = db.execute(text(
            "SELECT chart_id, pdx_code, pdx_poa, sdx, pcs, cpt, "
            "ed_review, ed_research, ed_resolution, ed_rationale, flagged, coder_notes, em_data, "
            "facility_level, profee_level, query_flag "
            "FROM practice_chart_drafts WHERE session_id=:s"
        ), {"s": sess_id}).fetchall()

        draft_map = {}
        for d in drafts:
            em_data = None
            if d[12]:
                try:
                    em_data = json.loads(d[12]) if isinstance(d[12], str) else d[12]
                except Exception:
                    em_data = None
            draft_map[d[0]] = {
                "pdx_code": d[1], "pdx_poa": d[2],
                "sdx": json.loads(d[3]) if isinstance(d[3], str) else (d[3] or []),
                "pcs": json.loads(d[4]) if isinstance(d[4], str) else (d[4] or []),
                "cpt": json.loads(d[5]) if isinstance(d[5], str) else (d[5] or []),
                "ed_review": d[6], "ed_research": d[7],
                "ed_resolution": d[8], "ed_rationale": d[9],
                "flagged": bool(d[10]), "coder_notes": d[11],
                "em_data": em_data,
                "facility_level": d[13], "profee_level": d[14],
                "query_flag": bool(d[15]),
            }

        return {
            "session_id": sess_id,
            "coder_name": coder_name,
            "specialty": specialty,
            "status": status,
            "show_results": bool(show_results),
            "charts": charts,
            "drafts": draft_map,
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Session load failed: {type(exc).__name__}: {exc}")


# ── Coder-facing: save draft (auto-save) ──────────────────────────────────────

@router.post("/practice-sessions/{session_id}/save-draft")
def save_draft(session_id: int, payload: SaveChartDraft, db: Session = Depends(get_db)):
    """
    Upsert per-chart code drafts for a session (called on every chart navigation).

    Also the heartbeat. A coder typing is a coder working, so this refreshes
    their claim — otherwise an hour of steady work would let the claim go stale
    underneath them, since nothing but re-opening the session touched it.
    """
    from sqlalchemy import text
    import json

    _touch(db, session_id, payload.device)

    sess = db.execute(text(
        "SELECT status FROM practice_sessions WHERE id=:s"
    ), {"s": session_id}).fetchone()
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found")
    if sess[0] == "submitted":
        raise HTTPException(status_code=400, detail="Session already submitted")

    # Update session status to in_progress
    db.execute(text(
        "UPDATE practice_sessions SET status='in_progress' WHERE id=:s AND status='pending'"
    ), {"s": session_id})

    for entry in payload.entries:
        existing = db.execute(text(
            "SELECT id FROM practice_chart_drafts WHERE session_id=:s AND chart_id=:c"
        ), {"s": session_id, "c": entry.chart_id}).fetchone()

        em_json = json.dumps(entry.em_data) if entry.em_data else None
        if existing:
            db.execute(text("""
                UPDATE practice_chart_drafts SET
                  pdx_code=:pdx, pdx_poa=:poa, sdx=:sdx, pcs=:pcs, cpt=:cpt,
                  facility_level=:facl, profee_level=:prol,
                  ed_review=:er, ed_research=:eres, ed_resolution=:erl, ed_rationale=:era,
                  em_data=:em, flagged=:fl, coder_notes=:cn, query_flag=:qf,
                  updated_at=CURRENT_TIMESTAMP
                WHERE session_id=:s AND chart_id=:c
            """), {
                "pdx": entry.pdx_code, "poa": entry.pdx_poa,
                "sdx": json.dumps(entry.sdx), "pcs": json.dumps(entry.pcs),
                "cpt": json.dumps(entry.cpt),
                "facl": entry.facility_level, "prol": entry.profee_level,
                "er": entry.ed_review, "eres": entry.ed_research,
                "erl": entry.ed_resolution, "era": entry.ed_rationale,
                "em": em_json,
                "fl": entry.flagged, "cn": entry.coder_notes, "qf": entry.query_flag,
                "s": session_id, "c": entry.chart_id,
            })
        else:
            db.execute(text("""
                INSERT INTO practice_chart_drafts
                  (session_id, chart_id, pdx_code, pdx_poa, sdx, pcs, cpt,
                   facility_level, profee_level,
                   ed_review, ed_research, ed_resolution, ed_rationale,
                   em_data, flagged, coder_notes, query_flag, updated_at)
                VALUES (:s, :c, :pdx, :poa, :sdx, :pcs, :cpt,
                        :facl, :prol,
                        :er, :eres, :erl, :era, :em, :fl, :cn, :qf, CURRENT_TIMESTAMP)
            """), {
                "s": session_id, "c": entry.chart_id,
                "pdx": entry.pdx_code, "poa": entry.pdx_poa,
                "sdx": json.dumps(entry.sdx), "pcs": json.dumps(entry.pcs),
                "cpt": json.dumps(entry.cpt),
                "facl": entry.facility_level, "prol": entry.profee_level,
                "er": entry.ed_review, "eres": entry.ed_research,
                "erl": entry.ed_resolution, "era": entry.ed_rationale,
                "em": em_json,
                "fl": entry.flagged, "cn": entry.coder_notes, "qf": entry.query_flag,
            })

    db.commit()
    return {"saved": len(payload.entries)}


# ── Coder-facing: final submit ────────────────────────────────────────────────

@router.post("/practice-sessions/{session_id}/submit")
def submit_practice_session(session_id: int, payload: SubmitPracticeSession, db: Session = Depends(get_db)):
    """
    Final submission — saves all entries, runs grading engine per chart,
    stores results. Coder sees only completion message unless show_results=True.
    """
    from sqlalchemy import text
    import json

    sess = db.execute(text(
        "SELECT id, batch_id, coder_name, specialty, show_results_to_coder, status, "
        "active_device, last_seen_at, (SELECT results_released_at FROM batches WHERE batches.id = practice_sessions.batch_id) "
        "FROM practice_sessions WHERE id=:s"
    ), {"s": session_id}).fetchone()
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found")
    if sess[5] == "submitted":
        raise HTTPException(status_code=400, detail="Already submitted")
    # The browser that holds the session is the one that may submit it —
    # opening was claimed, but a second browser could still post the submit.
    session_claim.check(sess[6], sess[7], payload.device)

    # A closed batch is the end of the work, and the token is the credential
    # for it — so closing is what expires a coder's access, rather than a clock
    # that would have to be guessed and would fire mid-batch.
    #
    # Only the trainer-side writes checked this: scoring a chart, a DRG
    # decision, a query decision and a re-grade. The coder's own submit did
    # not, so a token could still write results into a batch whose results had
    # already become the record.
    #
    # It gates the WRITE only. Reading a session and its feedback stays open
    # after closing, because a coder losing sight of their own result is a
    # training loss, not a security gain.
    assert_batch_open(db, sess[1], "submit this session")

    sess_id, batch_id, coder_name, specialty_str, on_submit = sess[:5]
    # A batch already released shows a late submitter their results at once.
    show_results = results_release.visible(on_submit, sess[8])
    specialty = Specialty(specialty_str)

    # Save final drafts
    for entry in payload.entries:
        em_json = json.dumps(entry.em_data) if entry.em_data else None
        existing = db.execute(text(
            "SELECT id FROM practice_chart_drafts WHERE session_id=:s AND chart_id=:c"
        ), {"s": session_id, "c": entry.chart_id}).fetchone()
        if existing:
            db.execute(text("""
                UPDATE practice_chart_drafts SET
                  pdx_code=:pdx, pdx_poa=:poa, sdx=:sdx, pcs=:pcs, cpt=:cpt,
                  facility_level=:facl, profee_level=:prol,
                  ed_review=:er, ed_research=:eres, ed_resolution=:erl, ed_rationale=:era,
                  em_data=:em, flagged=:fl, coder_notes=:cn, query_flag=:qf,
                  updated_at=CURRENT_TIMESTAMP
                WHERE session_id=:s AND chart_id=:c
            """), {
                "pdx": entry.pdx_code, "poa": entry.pdx_poa,
                "sdx": json.dumps(entry.sdx), "pcs": json.dumps(entry.pcs),
                "cpt": json.dumps(entry.cpt),
                "facl": entry.facility_level, "prol": entry.profee_level,
                "er": entry.ed_review, "eres": entry.ed_research,
                "erl": entry.ed_resolution, "era": entry.ed_rationale,
                "em": em_json,
                "fl": entry.flagged, "cn": entry.coder_notes, "qf": entry.query_flag,
                "s": session_id, "c": entry.chart_id,
            })
        else:
            db.execute(text("""
                INSERT INTO practice_chart_drafts
                  (session_id, chart_id, pdx_code, pdx_poa, sdx, pcs, cpt,
                   facility_level, profee_level,
                   ed_review, ed_research, ed_resolution, ed_rationale,
                   em_data, flagged, coder_notes, query_flag, updated_at)
                VALUES (:s, :c, :pdx, :poa, :sdx, :pcs, :cpt,
                        :facl, :prol,
                        :er, :eres, :erl, :era, :em, :fl, :cn, :qf, CURRENT_TIMESTAMP)
            """), {
                "s": session_id, "c": entry.chart_id,
                "pdx": entry.pdx_code, "poa": entry.pdx_poa,
                "sdx": json.dumps(entry.sdx), "pcs": json.dumps(entry.pcs),
                "cpt": json.dumps(entry.cpt),
                "facl": entry.facility_level, "prol": entry.profee_level,
                "er": entry.ed_review, "eres": entry.ed_research,
                "erl": entry.ed_resolution, "era": entry.ed_rationale,
                "em": em_json,
                "fl": entry.flagged, "cn": entry.coder_notes, "qf": entry.query_flag,
            })

    is_ed_batch = _is_ed(specialty)
    from .em_grading import (_is_em, grade_em_chart, derive_copa_level, derive_dr_level,
                             derive_risk_level, dpo_result_fields)
    is_em_batch = _is_em(specialty)

    if is_ed_batch:
        # E&D: store text responses, no auto-grading — goes to trainer rubric queue
        for entry in payload.entries:
            _upsert_ed_practice_result(db, session_id, entry, specialty)
    elif is_em_batch:
        # E/M MDM: auto-grade against em_answer_keys using MDM scoring engine.
        # The same loader every re-grade uses, so submit and re-grade agree.
        cfg = _em_scoring_cfg(db)
        for entry in payload.entries:
            em = entry.em_data or {}
            # Build sub dict with sub_ prefix for grading engine
            sub = _em_submission_dict(em)
            ak = _em_answer_key(db, entry.chart_id)
            if ak is None:
                _upsert_practice_result(db, session_id, entry, specialty, graded=False)
                continue
            scoring = grade_em_chart(ak, sub, cfg, cfg["overcoding_penalty"])
            # The grader's own total, never a hand-rolled sum of components.
            # Adding the six named components silently omitted the TIME score,
            # so every time-levelled chart was graded ~30 points low: a chart
            # with the right level, the right time and 2 of 3 diagnoses stored
            # 58 instead of 88.
            total = _half_up(scoring["total_score"])   # see _grade_em_entry
            pf = "PASS" if total >= cfg["pass_threshold"] else "FAIL"
            # Build feedback items from scoring breakdown for results display
            em_feedback = _em_feedback_items(scoring, ak, em, cfg)
            em_dx_ak = [{"code": c} for c in (json.loads(ak.get("dx_codes") or "[]")) if c]
            em_cpt_ak = normalise_cpts(ak.get("procedure_cpts", "[]"))
            _upsert_practice_result(db, session_id, entry, specialty, graded=True,
                                    result_kwargs={
                                        "weighted_score": total,
                                        "pass_fail": pf,
                                        "drg_flag": False,
                                        "em_dx_ak": em_dx_ak,
                                        "em_cpt_ak": em_cpt_ak,
                                        **dpo_result_fields(scoring.get("dpo")),
                                        "code_errors": scoring.get("code_errors") or [],
                                    },
                                    feedback_items=em_feedback, ak_rec=None)
    else:
        # IP / OP: auto-grade against answer key
        ip_cfg_row = db.query(ScoringConfig).filter(ScoringConfig.specialty_type == "IP").first()
        op_cfg_row = db.query(ScoringConfig).filter(ScoringConfig.specialty_type == "OP").first()
        edsp_cfg_row = db.query(ScoringConfig).filter(ScoringConfig.specialty_type == "EDSP").first()
        ip_cfg = cfg_from_db(ip_cfg_row) if ip_cfg_row else DEFAULT_IP_CFG
        op_cfg = cfg_from_db(op_cfg_row) if op_cfg_row else DEFAULT_OP_CFG
        edsp_cfg = cfg_from_db(edsp_cfg_row) if edsp_cfg_row else DEFAULT_EDSP_CFG

        for entry in payload.entries:
            chart = db.query(Chart).filter(Chart.id == entry.chart_id).first()
            if not chart:
                continue
            ak_rec = db.query(AnswerKey).filter(AnswerKey.chart_id == entry.chart_id).first()
            if not ak_rec:
                _upsert_practice_result(db, session_id, entry, specialty, graded=False)
                continue
            sub_data = {
                "pdx_code": entry.pdx_code or "",
                "pdx_poa": entry.pdx_poa or "",
                "sdx": entry.sdx, "pcs": entry.pcs, "cpt": entry.cpt,
                "facility_level": entry.facility_level or "",
                "profee_level": entry.profee_level or "",
            }
            result_kwargs, feedback_items = _grade_chart_for_sp(
                chart, ak_rec, sub_data, ip_cfg, op_cfg, edsp_cfg, db=db,
                drg_decision=drg_decision_for(db, session_id, entry.chart_id))
            _upsert_practice_result(db, session_id, entry, specialty, graded=True,
                                    result_kwargs=result_kwargs, feedback_items=feedback_items,
                                    ak_rec=ak_rec)

    # Mark submitted
    db.execute(text(
        "UPDATE practice_sessions SET status='submitted', submitted_at=CURRENT_TIMESTAMP WHERE id=:s"
    ), {"s": session_id})
    db.commit()

    # E&D never auto-shows results — always goes to trainer review
    if show_results and not is_ed_batch:
        results = _build_coder_results(session_id, db)
        return {"submitted": True, "show_results": True, "results": results}

    return {"submitted": True, "show_results": False, "is_ed": is_ed_batch}


def _upsert_ed_practice_result(db, session_id, entry, specialty):
    """Store E&D text responses — no auto-grading, ed_scored=False."""
    from sqlalchemy import text

    existing = db.execute(text(
        "SELECT id FROM practice_results WHERE session_id=:s AND chart_id=:c"
    ), {"s": session_id, "c": entry.chart_id}).fetchone()

    vals = {
        "s": session_id, "c": entry.chart_id, "sp": specialty.value,
        "er": entry.ed_review, "eres": entry.ed_research,
        "erl": entry.ed_resolution, "era": entry.ed_rationale,
    }
    if existing:
        db.execute(text("""
            UPDATE practice_results SET
              specialty=:sp, ed_review=:er, ed_research=:eres,
              ed_resolution=:erl, ed_rationale=:era, ed_scored=FALSE
            WHERE session_id=:s AND chart_id=:c
        """), vals)
    else:
        db.execute(text("""
            INSERT INTO practice_results
              (session_id, chart_id, specialty,
               ed_review, ed_research, ed_resolution, ed_rationale, ed_scored)
            VALUES (:s, :c, :sp, :er, :eres, :erl, :era, FALSE)
        """), vals)


def _sync_grading_result(db, session_id, chart_id, specialty, result_kwargs, feedback_items):
    """
    Mirror a graded practice result into grading_results / grading_feedback.

    Practice sessions write to practice_results (raw SQL), but every analytics
    endpoint and both PDF reports read the GradingResult ORM table. Without this
    mirror, in-browser practice work is invisible to all reporting.

    Keyed on (batch_id, coder_name, chart_id) so re-grading updates in place
    rather than duplicating.
    """
    from sqlalchemy import text
    from models.practicelab import GradingFeedback, GradingSection, IssueType, PassFail

    sess = db.execute(text(
        "SELECT batch_id, coder_name FROM practice_sessions WHERE id=:s"
    ), {"s": session_id}).fetchone()
    if not sess:
        return
    batch_id, coder_name = sess
    if batch_id is None or not coder_name:
        return

    r = result_kwargs or {}
    pf_raw = r.get("pass_fail")
    pass_fail = PassFail(pf_raw) if pf_raw in ("PASS", "FAIL") else None

    # Stable identity comes from the batch roster, which is where emp_id is
    # captured. Without it every report keys off a free-text name.
    emp_id = db.execute(text(
        "SELECT emp_id FROM batch_coders WHERE batch_id=:b AND coder_name=:n "
        "AND emp_id IS NOT NULL AND emp_id != '' LIMIT 1"
    ), {"b": batch_id, "n": coder_name}).fetchone()
    emp_id = emp_id[0] if emp_id else None

    row = (db.query(GradingResult)
           .filter(GradingResult.batch_id == batch_id,
                   GradingResult.coder_name == coder_name,
                   GradingResult.chart_id == chart_id)
           .first())
    if row is None:
        row = GradingResult(batch_id=batch_id, submission_id=None,
                            coder_name=coder_name, chart_id=chart_id,
                            specialty=specialty)
        db.add(row)

    row.emp_id = emp_id or row.emp_id
    row.specialty = specialty
    row.total_score = r.get("weighted_score")
    row.pass_fail = pass_fail
    row.drg_flag = bool(r.get("drg_flag", False))
    for f in ("pdx_score", "sdx_score", "pcs_score", "cpt_score", "drg_score",
              "dpo_dx_accuracy", "dpo_poa_accuracy", "dpo_proc_accuracy",
              "dpo_overall_accuracy", "dpo_dx_correct", "dpo_dx_total",
              "dpo_poa_correct", "dpo_poa_total", "dpo_proc_correct", "dpo_proc_total",
              "dpo_em_accuracy", "dpo_em_correct", "dpo_em_total"):
        if f in r:
            setattr(row, f, r[f])
    db.flush()

    # Replace feedback rows. E/M's free-text coaching lines don't map to the
    # IssueType/GradingSection enums and are skipped; its code errors arrive
    # as result_kwargs["code_errors"] in the same shape IP and OP use.
    db.query(GradingFeedback).filter(GradingFeedback.result_id == row.id).delete()
    valid_sections = {s.value for s in GradingSection}
    valid_issues = {i.value for i in IssueType}
    # E/M and ED Profee: their own feedback is free text for the coder's
    # screen; the structured code errors come with the result, so every
    # error table reads E/M from the same place as IP and OP.
    for item in list(feedback_items or []) + list(r.get("code_errors") or []):
        section = str(item.get("section") or "")
        issue = str(item.get("issue") or item.get("issue_type") or "")
        if section not in valid_sections or issue not in valid_issues:
            continue
        db.add(GradingFeedback(
            result_id=row.id,
            section=GradingSection(section),
            issue_type=IssueType(issue),
            ak_code=(item.get("ak_code") or None),
            coder_code=(item.get("coder_code") or None),
            detail=(item.get("detail") or None),
        ))


def _upsert_practice_result(db, session_id, entry, specialty, graded=False,
                            result_kwargs=None, feedback_items=None, ak_rec=None):
    from sqlalchemy import text
    import json

    existing = db.execute(text(
        "SELECT id FROM practice_results WHERE session_id=:s AND chart_id=:c"
    ), {"s": session_id, "c": entry.chart_id}).fetchone()

    if graded and result_kwargs:
        r = result_kwargs
        fb = feedback_items or []
        pdx_ak = ak_rec.pdx_code if ak_rec else None
        pdx_ok = (entry.pdx_code or "").strip().upper().replace(".", "") == \
                 (pdx_ak or "").strip().upper().replace(".", "") if pdx_ak else None
        # E/M is a property of the SPECIALTY, never of whether form data
        # arrived: the coding screen sent a blank E/M form with every chart,
        # and keying on it stored empty SDx and CPT lists for every IP, OP and
        # ED Single Path result (CR-012-Nov).
        is_em_result = _is_em(specialty)
        em_dx_sub, em_cpt_sub = _em_result_mirror(entry) if is_em_result else (None, None)
        vals = {
            "s": session_id, "c": entry.chart_id, "sp": specialty.value,
            "tot": r.get("weighted_score"), "pf": r.get("pass_fail"),
            "drg_f": bool(r.get("drg_flag", False)),
            "fb": json.dumps(fb),
            "pdx_sub": entry.pdx_code, "pdx_ak": pdx_ak, "pdx_ok": pdx_ok,
            "sdx_sub": json.dumps(em_dx_sub if em_dx_sub is not None else entry.sdx),
            "sdx_ak": json.dumps((r.get("em_dx_ak") or []) if is_em_result else (ak_rec.sdx or []) if ak_rec else []),
            "pcs_sub": json.dumps(entry.pcs),
            "pcs_ak": json.dumps(ak_rec.pcs or []) if ak_rec else "[]",
            "cpt_sub": json.dumps(em_cpt_sub if em_cpt_sub is not None else entry.cpt),
            "cpt_ak": json.dumps((r.get("em_cpt_ak") or []) if is_em_result else (ak_rec.cpt or []) if ak_rec else []),
            "qf": bool(entry.query_flag),
        }
    else:
        vals = {
            "s": session_id, "c": entry.chart_id, "sp": specialty.value,
            "tot": None, "pf": None, "drg_f": False, "fb": "[]",
            "pdx_sub": entry.pdx_code, "pdx_ak": None, "pdx_ok": None,
            "sdx_sub": json.dumps(entry.sdx), "sdx_ak": "[]",
            "pcs_sub": json.dumps(entry.pcs), "pcs_ak": "[]",
            "cpt_sub": json.dumps(entry.cpt), "cpt_ak": "[]",
            "qf": bool(entry.query_flag),
        }

    if existing:
        db.execute(text("""
            UPDATE practice_results SET
              specialty=:sp, total_score=:tot, pass_fail=:pf, drg_flag=:drg_f,
              feedback=:fb, pdx_submitted=:pdx_sub, pdx_answer_key=:pdx_ak, pdx_correct=:pdx_ok,
              sdx_submitted=:sdx_sub, sdx_answer_key=:sdx_ak,
              pcs_submitted=:pcs_sub, pcs_answer_key=:pcs_ak,
              cpt_submitted=:cpt_sub, cpt_answer_key=:cpt_ak,
              query_flag=:qf
            WHERE session_id=:s AND chart_id=:c
        """), vals)
    else:
        db.execute(text("""
            INSERT INTO practice_results
              (session_id, chart_id, specialty, total_score, pass_fail, drg_flag,
               feedback, pdx_submitted, pdx_answer_key, pdx_correct,
               sdx_submitted, sdx_answer_key,
               pcs_submitted, pcs_answer_key,
               cpt_submitted, cpt_answer_key, query_flag)
            VALUES
              (:s, :c, :sp, :tot, :pf, :drg_f, :fb,
               :pdx_sub, :pdx_ak, :pdx_ok,
               :sdx_sub, :sdx_ak, :pcs_sub, :pcs_ak, :cpt_sub, :cpt_ak, :qf)
        """), vals)

    # Mirror into grading_results so analytics + PDF reports can see this work
    if graded and result_kwargs:
        _sync_grading_result(db, session_id, entry.chart_id, specialty,
                             result_kwargs, feedback_items)


def _minutes_since(value) -> int:
    """How long ago a browser last spoke, or -1 when it never has."""
    from datetime import datetime, timezone
    if value is None:
        return -1
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return -1
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return max(0, int((datetime.now(timezone.utc) - value).total_seconds() // 60))


def _iso(v):
    """
    Timestamps written by raw SQL come back as datetimes on Postgres and as
    strings on SQLite. Both reach the API layer, so neither may be assumed.
    """
    if not v:
        return None
    return v.isoformat() if hasattr(v, "isoformat") else v


def _build_coder_results(session_id: int, db, for_trainer: bool = False) -> list:
    from sqlalchemy import text
    import json

    rows = db.execute(text("""
        SELECT pr.chart_id, c.chart_number, c.category,
               pr.specialty, pr.total_score, pr.pass_fail, pr.drg_flag,
               pr.pdx_submitted, pr.pdx_answer_key, pr.pdx_correct,
               pr.sdx_submitted, pr.sdx_answer_key,
               pr.pcs_submitted, pr.pcs_answer_key,
               pr.cpt_submitted, pr.cpt_answer_key,
               pr.feedback, pcd.flagged, pcd.coder_notes,
               pr.ed_review, pr.ed_research, pr.ed_resolution, pr.ed_rationale,
               pr.ed_scored, pr.ed_review_pass, pr.ed_research_coding_pass,
               pr.ed_research_payer_pass, pr.ed_research_nuances_pass,
               pr.ed_resolution_pass, pr.ed_rationale_tier, pr.ed_trainer_note,
               pr.drg_reviewed, pr.drg_override,
               pr.query_flag, pr.query_reviewed, pr.query_verdict,
               pr.query_trainer_note, pr.query_reviewed_by, pr.query_reviewed_at,
               pcd.em_data, pcd.sdx, pcd.pcs, pcd.cpt, pcd.pdx_poa,
               pr.drg_reviewed_by
        FROM practice_results pr
        JOIN charts c ON c.id = pr.chart_id
        LEFT JOIN practice_chart_drafts pcd
          ON pcd.session_id=pr.session_id AND pcd.chart_id=pr.chart_id
        WHERE pr.session_id=:s
        ORDER BY c.chart_number
    """), {"s": session_id}).fetchall()

    def _j(v): return json.loads(v) if isinstance(v, str) else (v or [])
    def _b(v): return bool(v) if v is not None else None

    results = []
    for r in rows:
        results.append({
            "chart_id": r[0], "chart_number": r[1], "category": r[2],
            "specialty": r[3], "total_score": r[4], "pass_fail": r[5],
            "drg_flag": bool(r[6]),
            "pdx_submitted": r[7], "pdx_answer_key": r[8],
            "pdx_correct": _b(r[9]),
            "sdx_submitted": _j(r[10]), "sdx_answer_key": _j(r[11]),
            "pcs_submitted": _j(r[12]), "pcs_answer_key": _j(r[13]),
            "cpt_submitted": _j(r[14]), "cpt_answer_key": _j(r[15]),
            "feedback": _j(r[16]),
            "flagged": bool(r[17]) if r[17] is not None else False,
            "coder_notes": r[18],
            "ed_review": r[19], "ed_research": r[20],
            "ed_resolution": r[21], "ed_rationale": r[22],
            "ed_scored": bool(r[23]) if r[23] is not None else False,
            "ed_review_pass": _b(r[24]), "ed_research_coding_pass": _b(r[25]),
            "ed_research_payer_pass": _b(r[26]), "ed_research_nuances_pass": _b(r[27]),
            "ed_resolution_pass": _b(r[28]),
            "ed_rationale_tier": r[29], "ed_trainer_note": r[30],
            "drg_reviewed": bool(r[31]) if r[31] is not None else False,
            "drg_override": r[32],
            # Pending: the triggers flagged the chart and no trainer has
            # decided the DRG, so it has no score yet.
            "drg_pending": bool(r[6]) and not r[31] and r[4] is None,
            "drg_reviewed_by": r[44] if for_trainer else None,
            "query_flag": bool(r[33]) if r[33] is not None else False,
            "query_reviewed": bool(r[34]) if r[34] is not None else False,
            "query_verdict": r[35], "query_trainer_note": r[36],
            "query_reviewed_by": r[37],
            "query_reviewed_at": _iso(r[38]),
        })

    # The full side-by-side — what was right as well as what was wrong — built
    # once here so both review screens and the Excel export render the same
    # thing. E/M needs the key's MDM elements and the coder's ticks, which
    # live outside practice_results, so they are read per chart.
    from services.practice_review import build_review, is_em_specialty, is_ed_rubric_specialty
    from services.practice_result_lists import pick
    # Code-graded results (IP, OP, ED Single Path): repair lists stored empty
    # before CR-012-Nov from the coder's draft and the answer key, and carry
    # the principal diagnosis POA from both sides — practice_results has no
    # column for it, so the review could never show it.
    coded_ids = [res["chart_id"] for res in results
                 if not is_em_specialty(res["specialty"]) and not is_ed_rubric_specialty(res["specialty"])]
    keys = {k.chart_id: k for k in db.query(AnswerKey).filter(AnswerKey.chart_id.in_(coded_ids))} if coded_ids else {}
    for res, r in zip(results, rows):
        if res["chart_id"] not in coded_ids:
            continue
        k = keys.get(res["chart_id"])
        res["sdx_submitted"] = pick(res["sdx_submitted"], r[40])
        res["pcs_submitted"] = pick(res["pcs_submitted"], r[41])
        res["cpt_submitted"] = pick(res["cpt_submitted"], r[42])
        res["pdx_poa_submitted"] = r[43] or ""
        # Graded = a total exists, OR the chart is waiting on a DRG decision
        # (it has no total until then, and still has its key).
        if k is not None and (res["total_score"] is not None or res.get("drg_pending")):
            res["sdx_answer_key"] = pick(res["sdx_answer_key"], k.sdx)
            res["pcs_answer_key"] = pick(res["pcs_answer_key"], k.pcs)
            res["cpt_answer_key"] = pick(res["cpt_answer_key"], k.cpt)
            res["pdx_poa_answer_key"] = k.pdx_poa or ""
    # Accuracy (DPO) per chart, when — and only when — the batch is scored on
    # it (2026-12: the coder sees their DPO on their own results, as the
    # auditor sees theirs). Read from the mirrored grading row, where it was
    # computed; never recomputed here.
    from models import Batch, GradingResult
    sess_row = db.execute(text(
        "SELECT batch_id, coder_name FROM practice_sessions WHERE id=:s"), {"s": session_id}).fetchone()
    batch = db.query(Batch).filter(Batch.id == sess_row[0]).first() if sess_row and sess_row[0] else None
    # Trainers always see it (2026-12); the coder only when the batch says so.
    # The coder needs the batch's coder switch (use_dpo); the trainer needs
    # the batch's report switch (dpo_reports, default on).
    from .shared import dpo_reported
    if batch is not None and dpo_reported(batch) and (
            for_trainer or getattr(batch, "use_dpo", False)):
        graded = {g.chart_id: g for g in db.query(GradingResult).filter(
            GradingResult.batch_id == batch.id, GradingResult.coder_name == sess_row[1])}
        for res in results:
            g = graded.get(res["chart_id"])
            if g is None or g.dpo_overall_accuracy is None:
                continue
            res["dpo"] = {
                "overall": g.dpo_overall_accuracy,
                "parts": [
                    {"label": label, "accuracy": acc, "correct": c, "total": t}
                    for label, acc, c, t in (
                        ("Diagnosis", g.dpo_dx_accuracy, g.dpo_dx_correct, g.dpo_dx_total),
                        ("POA", g.dpo_poa_accuracy, g.dpo_poa_correct, g.dpo_poa_total),
                        ("Procedure", g.dpo_proc_accuracy, g.dpo_proc_correct, g.dpo_proc_total),
                        ("E/M code", g.dpo_em_accuracy, g.dpo_em_correct, g.dpo_em_total))
                    if t],
            }

    em_cfg = None
    for res, r in zip(results, rows):
        ak = em = None
        if is_em_specialty(res["specialty"]):
            if em_cfg is None:
                em_cfg = _em_scoring_cfg(db)
            ak = _em_answer_key(db, res["chart_id"])
            raw = r[39]
            try:
                em = json.loads(raw) if isinstance(raw, str) else (raw or {})
            except ValueError:
                em = {}
        try:
            res["review"] = build_review(res, ak, em, em_cfg)
        except Exception as exc:  # noqa: BLE001
            # The review is additive. A builder fault on some legacy row must
            # not take down the results it sits beside, which worked before
            # it existed; the screens fall back to the scoring notes.
            import logging
            logging.getLogger(__name__).warning(
                "practice review build failed (session %s, chart %s): %s",
                session_id, res["chart_id"], exc)
            res["review"] = None
    from services.practice_review import describe_review
    describe_review(db, results)
    return results


# ── Trainer-facing: list sessions for a batch ────────────────────────────────

@router.get("/practice-sessions/batch/{batch_id}")
def list_practice_sessions(batch_id: int, cycle_id: Optional[int] = None, db: Session = Depends(get_db)):
    from sqlalchemy import text

    q = "SELECT id, coder_name, specialty, token, status, submitted_at, " \
        "show_results_to_coder, active_device, last_seen_at " \
        "FROM practice_sessions WHERE batch_id=:b"
    params: dict = {"b": batch_id}
    if cycle_id:
        q += " AND cycle_id=:c"
        params["c"] = cycle_id
    q += " ORDER BY coder_name"

    rows = db.execute(text(q), params).fetchall()
    return {"sessions": [
        {
            "session_id": r[0], "coder_name": r[1], "specialty": r[2],
            "token": r[3], "status": r[4],
            "submitted_at": _iso(r[5]),
            "show_results_to_coder": bool(r[6]),
            # Whether a browser is currently holding this session, and how long
            # ago it last spoke. A trainer asked "why can't my coder get in?"
            # needs to see the hold before deciding to release it.
            "held": bool(r[7]) and r[4] != "submitted",
            "held_minutes_ago": _minutes_since(r[8]),
        }
        for r in rows
    ], "results": _release_state(db, batch_id)}


def _release_state(db, batch_id: int) -> dict:
    """Whether this batch's coders can see their results, and who has submitted."""
    from sqlalchemy import text
    b = db.execute(text("SELECT results_released_at, results_released_by FROM batches WHERE id=:b"),
                   {"b": batch_id}).fetchone()
    on_submit, submitted, total = db.execute(text(
        "SELECT MAX(CASE WHEN show_results_to_coder THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN status='submitted' THEN 1 ELSE 0 END), COUNT(*) "
        "FROM practice_sessions WHERE batch_id=:b"), {"b": batch_id}).fetchone()
    return {
        "on_submit": bool(on_submit),
        "released_at": _iso(b[0]) if b else None,
        "released_by": b[1] if b else None,
        "submitted": int(submitted or 0),
        "not_submitted": int((total or 0) - (submitted or 0)),
    }


class ResultsRelease(BaseModel):
    trainer_name: str = ""


@router.post("/practice-sessions/batch/{batch_id}/release-results")
def release_batch_results(batch_id: int, payload: ResultsRelease, db: Session = Depends(get_db)):
    """
    Let every coder who has submitted see their results; anyone submitting
    afterwards sees theirs on submitting. Never waits for the whole batch, and
    works on a closed batch — most releases come after closing. No passphrase,
    as for the other access actions; the trainer's name is logged.
    """
    from sqlalchemy import text
    from datetime import datetime, timezone
    if not db.execute(text("SELECT 1 FROM batches WHERE id=:b"), {"b": batch_id}).fetchone():
        raise HTTPException(status_code=404, detail="Batch not found")
    now = datetime.now(timezone.utc)
    who = (payload.trainer_name or "").strip() or "Trainer"
    db.execute(text("UPDATE batches SET results_released_at=:t, results_released_by=:w WHERE id=:b"),
               {"t": now, "w": who, "b": batch_id})
    st = _release_state(db, batch_id)
    session_events.record(
        db, "practicelab", batch_id, "results-release", actor=who,
        details=f"Results released to {st['submitted']} submitted ({st['not_submitted']} not yet submitted).")
    db.commit()
    return _release_state(db, batch_id)


@router.post("/practice-sessions/batch/{batch_id}/withdraw-results")
def withdraw_batch_results(batch_id: int, payload: ResultsRelease, db: Session = Depends(get_db)):
    """Hide results again at once, however they were released — one statement for the batch."""
    from sqlalchemy import text
    if not db.execute(text("SELECT 1 FROM batches WHERE id=:b"), {"b": batch_id}).fetchone():
        raise HTTPException(status_code=404, detail="Batch not found")
    db.execute(text("UPDATE batches SET results_released_at=NULL, results_released_by=NULL WHERE id=:b"),
               {"b": batch_id})
    db.execute(text("UPDATE practice_sessions SET show_results_to_coder=FALSE WHERE batch_id=:b"),
               {"b": batch_id})
    session_events.record(db, "practicelab", batch_id, "results-withdraw", actor=payload.trainer_name,
                          details="Results withdrawn; coders no longer see them.")
    db.commit()
    return _release_state(db, batch_id)


class ReleaseSession(BaseModel):
    released_by: str = ""


@router.post("/practice-sessions/{session_id}/release")
def release_practice_session(session_id: int, payload: ReleaseSession,
                             db: Session = Depends(get_db)):
    """
    Let go of the browser holding this session.

    A session is claimed by one browser so the same access code cannot be
    worked from two machines. The claim is identified by a tag in that
    browser's storage, and it expires on its own after a period of silence —
    which covers a closed tab, a closed browser, even a reboot, because the tag
    survives all of those.

    What it does not cover is the tag CHANGING while the session is live: a
    coder who opens the link in a different browser, or in a private window, or
    whose site data is cleared, arrives looking like a stranger and is refused
    entry to their own work until the idle window passes. Nothing they can do
    fixes it, because the device they are told to close is the one in front of
    them.

    So a trainer can hand it back. This clears the hold and nothing else — the
    drafts, the charts and the progress are untouched, and the coder's next
    attempt simply succeeds.
    """
    from sqlalchemy import text
    row = db.execute(text(
        "SELECT id, batch_id, coder_name FROM practice_sessions WHERE id=:s"),
        {"s": session_id}).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Practice session not found")
    db.execute(text(
        "UPDATE practice_sessions SET active_device=NULL, last_seen_at=NULL "
        "WHERE id=:s"), {"s": session_id})
    session_events.record(
        db, "practicelab", row[1], "release", actor=payload.released_by,
        session_id=row[0], person=row[2],
        details="Released the browser holding the session; drafts unchanged.")
    db.commit()
    return {"released": True, "session_id": session_id}


class ReissueSession(BaseModel):
    reissued_by: str = ""


@router.post("/practice-sessions/{session_id}/reissue")
def reissue_practice_session(session_id: int, payload: ReissueSession,
                             db: Session = Depends(get_db)):
    """
    Give this session a new access code; the old one stops working at once.

    For a code that was shared or lost. Drafts, results and status stay on the
    session — they hang off its id, not its code — and the browser hold is
    cleared, because whoever holds the old code is who is being shut out.
    """
    from sqlalchemy import text
    from services.session_tokens import unique_token
    row = db.execute(text(
        "SELECT id, batch_id, coder_name, token FROM practice_sessions WHERE id=:s"),
        {"s": session_id}).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Practice session not found")
    token = unique_token(db, _gen_token, "practice_sessions", "token")
    db.execute(text(
        "UPDATE practice_sessions SET token=:t, active_device=NULL, last_seen_at=NULL "
        "WHERE id=:s"), {"t": token, "s": session_id})
    session_events.record(
        db, "practicelab", row[1], "reissue", actor=payload.reissued_by,
        session_id=row[0], person=row[2],
        details=f"New access code issued; the old code {row[3]} no longer works. Work unchanged.")
    db.commit()
    return {"session_id": session_id, "old_token": row[3], "token": token}


# ── Trainer-facing: view one coder's submission ───────────────────────────────

@router.get("/practice-sessions/{session_id}/review")
def trainer_review_session(session_id: int, db: Session = Depends(get_db)):
    from sqlalchemy import text

    sess = db.execute(text(
        "SELECT coder_name, specialty, status, submitted_at FROM practice_sessions WHERE id=:s"
    ), {"s": session_id}).fetchone()
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found")

    results = _build_coder_results(session_id, db, for_trainer=True)
    return {
        "session_id": session_id,
        "coder_name": sess[0], "specialty": sess[1],
        "status": sess[2],
        "submitted_at": _iso(sess[3]),
        "charts": results,
    }



# ── Review export (Excel) ─────────────────────────────────────────────────────

def _review_xlsx_response(session_id: int, db):
    from fastapi.responses import Response
    from sqlalchemy import text
    from services.practice_review import review_workbook

    sess = db.execute(text(
        "SELECT coder_name, specialty, submitted_at FROM practice_sessions WHERE id=:s"
    ), {"s": session_id}).fetchone()
    header = {"coder_name": sess[0], "specialty": sess[1], "submitted_at": _iso(sess[2])}
    data = review_workbook(header, _build_coder_results(session_id, db))
    safe = "".join(ch if ch.isalnum() else "_" for ch in (sess[0] or "coder")).strip("_")
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition":
                 'attachment; filename="PracticeReview_%s_%d.xlsx"' % (safe or "coder", session_id)},
    )


@router.get("/practice-sessions/{session_id}/review/export")
def export_review_trainer(session_id: int, db: Session = Depends(get_db)):
    """The trainer's Review screen as a workbook — same content, every line."""
    from sqlalchemy import text
    row = db.execute(text(
        "SELECT status FROM practice_sessions WHERE id=:s"), {"s": session_id}).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Session not found")
    if row[0] != "submitted":
        raise HTTPException(status_code=400, detail="Session not yet submitted")
    return _review_xlsx_response(session_id, db)


@router.get("/practice-sessions/by-token/{token}/review/export")
def export_review_coder(token: str, db: Session = Depends(get_db)):
    """
    The coder's own results as a workbook. Gated exactly as the results screen
    is: submitted, and released to the coder. A coder whose trainer has not
    released results must not get them by downloading instead.
    """
    from sqlalchemy import text
    row = db.execute(text(
        "SELECT id, status, show_results_to_coder, submitted_at, (SELECT results_released_at FROM batches WHERE batches.id = practice_sessions.batch_id) "
        "FROM practice_sessions WHERE token=:t"
    ), {"t": token}).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Practice session not found")
    assert_view_open(row[1], results_release.view_start(row[2], row[4], row[3]))
    if row[1] != "submitted":
        raise HTTPException(status_code=400, detail="Session not yet submitted")
    if not results_release.visible(row[2], row[4]):
        raise HTTPException(status_code=403, detail="Results have not been released")
    return _review_xlsx_response(row[0], db)

# ── Trainer-facing: batch grid view ──────────────────────────────────────────

@router.get("/practice-sessions/batch/{batch_id}/grid")
def batch_practice_grid(batch_id: int, cycle_id: Optional[int] = None, db: Session = Depends(get_db)):
    """
    Returns a grid: coders × charts with per-cell scores.
    Also returns insight lines derived from the grid.
    """
    from sqlalchemy import text
    import json

    q = ("SELECT ps.id, ps.coder_name, ps.status, ps.submitted_at "
         "FROM practice_sessions ps WHERE ps.batch_id=:b")
    params: dict = {"b": batch_id}
    if cycle_id:
        q += " AND ps.cycle_id=:c"
        params["c"] = cycle_id

    sessions = db.execute(text(q), params).fetchall()
    if not sessions:
        return {"coders": [], "charts": [], "grid": [], "insights": []}

    submitted = [s for s in sessions if s[2] == "submitted"]
    all_chart_ids: set[int] = set()
    coder_results: dict[str, dict] = {}

    for sess in submitted:
        sess_id, coder_name = sess[0], sess[1]
        rows = db.execute(text(
            "SELECT pr.chart_id, c.chart_number, pr.total_score, pr.pass_fail, pr.drg_flag "
            "FROM practice_results pr JOIN charts c ON c.id=pr.chart_id WHERE pr.session_id=:s"
        ), {"s": sess_id}).fetchall()
        coder_results[coder_name] = {}
        for r in rows:
            all_chart_ids.add(r[0])
            coder_results[coder_name][r[0]] = {
                "chart_number": r[1], "total_score": r[2],
                "pass_fail": r[3], "drg_flag": bool(r[4]),
                "session_id": sess_id,
            }

    # Build ordered chart list
    chart_order = []
    for cid in sorted(all_chart_ids):
        chart = db.query(Chart).filter(Chart.id == cid).first()
        if chart:
            chart_order.append({"chart_id": cid, "chart_number": chart.chart_number,
                                 "category": chart.category or ""})

    # Build grid rows
    grid = []
    for sess in sessions:
        sess_id, coder_name, status, submitted_at = sess
        row = {
            "coder_name": coder_name, "status": status,
            "session_id": sess_id,
            "submitted_at": _iso(submitted_at),
            "charts": {},
        }
        if coder_name in coder_results:
            scores = [v["total_score"] for v in coder_results[coder_name].values() if v["total_score"] is not None]
            row["avg_score"] = round(sum(scores) / len(scores), 1) if scores else None
            row["charts"] = coder_results[coder_name]
        else:
            row["avg_score"] = None
        grid.append(row)

    # ── Insights ─────────────────────────────────────────────────────────────
    insights = []
    if submitted:
        # Most missed chart
        chart_fails: dict[int, int] = {}
        chart_attempts: dict[int, int] = {}
        for coder_name, charts in coder_results.items():
            for cid, v in charts.items():
                chart_attempts[cid] = chart_attempts.get(cid, 0) + 1
                if v["pass_fail"] == "FAIL" or (v["total_score"] is not None and v["total_score"] < 80):
                    chart_fails[cid] = chart_fails.get(cid, 0) + 1

        if chart_fails:
            worst_cid = max(chart_fails, key=lambda k: chart_fails[k])
            worst_chart = next((c for c in chart_order if c["chart_id"] == worst_cid), None)
            if worst_chart:
                total = chart_attempts.get(worst_cid, 1)
                insights.append(
                    f"{worst_chart['chart_number']} is the most missed chart "
                    f"({chart_fails[worst_cid]}/{total} coders failed)"
                )

        # Weakest coder
        coder_avgs = [(r["coder_name"], r["avg_score"]) for r in grid if r.get("avg_score") is not None]
        if coder_avgs:
            weakest = min(coder_avgs, key=lambda x: x[1])
            charts_failed = sum(
                1 for v in coder_results.get(weakest[0], {}).values()
                if v["total_score"] is not None and v["total_score"] < 80
            )
            total_charts = len(coder_results.get(weakest[0], {}))
            insights.append(
                f"{weakest[0]} has the lowest average ({weakest[1]}%) — "
                f"{charts_failed}/{total_charts} charts below 80%"
            )

        # DRG flag count
        drg_flags = sum(
            1 for charts in coder_results.values()
            for v in charts.values() if v.get("drg_flag")
        )
        if drg_flags:
            insights.append(f"{drg_flags} DRG flag{'s' if drg_flags != 1 else ''} pending trainer review")

        # Pending submissions
        pending = len([s for s in sessions if s[2] != "submitted"])
        if pending:
            insights.append(f"{pending} coder{'s' if pending != 1 else ''} yet to submit")

    return {
        "sessions": [{"session_id": s[0], "coder_name": s[1], "status": s[2]} for s in sessions],
        "charts": chart_order,
        "grid": grid,
        "insights": insights,
    }


# ── Trainer-facing: score E&D practice chart ─────────────────────────────────

ED_RUBRIC_WEIGHTS = {
    "review_pass": 30,
    "research_coding_pass": 10,
    "research_payer_pass": 10,
    "research_nuances_pass": 10,
    "resolution_pass": 35,
}
ED_RATIONALE_SCORES = {"acceptable": 5, "needs_improvement": 3, "not_acceptable": 0}
ED_PASS_THRESHOLD = 80


class EDPracticeScore(BaseModel):
    review_pass: bool
    research_coding_pass: bool
    research_payer_pass: bool
    research_nuances_pass: bool
    resolution_pass: bool
    rationale_tier: str  # acceptable | needs_improvement | not_acceptable
    trainer_note: Optional[str] = None
    graded_by: str


@router.post("/practice-sessions/{session_id}/chart/{chart_id}/score-ed")
def score_ed_practice_chart(
    session_id: int, chart_id: int,
    payload: EDPracticeScore, db: Session = Depends(get_db)
):
    """Trainer scores one E&D chart in a practice session using the rubric."""
    from sqlalchemy import text

    sess = db.execute(text(
        "SELECT specialty, status, batch_id FROM practice_sessions WHERE id=:s"
    ), {"s": session_id}).fetchone()
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found")
    if not _is_ed(Specialty(sess[0])):
        raise HTTPException(status_code=400, detail="Rubric scoring only applies to E&D sessions")
    assert_batch_open(db, sess[2], "score this chart")

    score = sum(v for k, v in ED_RUBRIC_WEIGHTS.items() if getattr(payload, k))
    score += ED_RATIONALE_SCORES.get(payload.rationale_tier, 0)
    pf = "PASS" if score >= ED_PASS_THRESHOLD else "FAIL"

    existing = db.execute(text(
        "SELECT id FROM practice_results WHERE session_id=:s AND chart_id=:c"
    ), {"s": session_id, "c": chart_id}).fetchone()

    vals = {
        "s": session_id, "c": chart_id, "sp": sess[0], "tot": score, "pf": pf,
        "rp": payload.review_pass, "rcp": payload.research_coding_pass,
        "rpp": payload.research_payer_pass, "rnp": payload.research_nuances_pass,
        "resp": payload.resolution_pass, "rt": payload.rationale_tier,
        "tn": payload.trainer_note, "gb": payload.graded_by,
    }

    if existing:
        db.execute(text("""
            UPDATE practice_results SET
              specialty=:sp, total_score=:tot, pass_fail=:pf, ed_scored=TRUE,
              ed_review_pass=:rp, ed_research_coding_pass=:rcp,
              ed_research_payer_pass=:rpp, ed_research_nuances_pass=:rnp,
              ed_resolution_pass=:resp, ed_rationale_tier=:rt,
              ed_trainer_note=:tn, ed_graded_by=:gb
            WHERE session_id=:s AND chart_id=:c
        """), vals)
    else:
        db.execute(text("""
            INSERT INTO practice_results
              (session_id, chart_id, specialty, ed_scored, total_score, pass_fail,
               ed_review_pass, ed_research_coding_pass, ed_research_payer_pass,
               ed_research_nuances_pass, ed_resolution_pass,
               ed_rationale_tier, ed_trainer_note, ed_graded_by)
            VALUES (:s, :c, :sp, TRUE, :tot, :pf, :rp, :rcp, :rpp, :rnp, :resp, :rt, :tn, :gb)
        """), vals)

    db.commit()
    return {"scored": True, "total_score": score, "pass_fail": pf}


# ── Trainer-facing: DRG review for a practice result ─────────────────────────

class DRGReviewPayload(BaseModel):
    drg_error: bool          # True = DRG wrong (score 0), False = DRG correct (full weight)
    reviewed_by: str = "Trainer"

@router.post("/practice-sessions/{session_id}/chart/{chart_id}/drg-review")
def drg_review_practice_chart(
    session_id: int, chart_id: int,
    payload: DRGReviewPayload, db: Session = Depends(get_db)
):
    """
    The trainer's answer to "Is the coder's DRG correct?".

    drg_error=False -> DRG correct, it earns its weight; True -> DRG wrong, 0.
    The chart is re-scored from its sections (chart_grading.apply_drg_decision),
    the same path the Grading tab's DRG Review uses, so a repeat or a changed
    decision lands on the same number rather than compounding.
    """
    from sqlalchemy import text

    exists = db.execute(text(
        "SELECT drg_flag FROM practice_results WHERE session_id=:s AND chart_id=:c"
    ), {"s": session_id, "c": chart_id}).fetchone()
    if not exists:
        raise HTTPException(status_code=404, detail="Result not found")
    if not exists[0]:
        raise HTTPException(status_code=400, detail="This chart was not flagged for DRG review")

    _sess_batch = db.execute(text(
        "SELECT batch_id, coder_name FROM practice_sessions WHERE id=:s"
    ), {"s": session_id}).fetchone()
    if _sess_batch:
        assert_batch_open(db, _sess_batch[0], "record a DRG decision")

    out = apply_drg_decision(db, session_id, chart_id, payload.drg_error, payload.reviewed_by)
    db.commit()
    return out


# ── Trainer-facing: physician query review ───────────────────────────────────

QUERY_VERDICTS = {"appropriate", "not_warranted", "poorly_framed"}


class QueryReviewPayload(BaseModel):
    verdict: str             # appropriate | not_warranted | poorly_framed
    trainer_note: Optional[str] = None
    reviewed_by: str = "Trainer"


@router.post("/practice-sessions/{session_id}/chart/{chart_id}/query-review")
def query_review_practice_chart(
    session_id: int, chart_id: int,
    payload: QueryReviewPayload, db: Session = Depends(get_db)
):
    """
    Trainer's verdict on a physician query the coder raised.

    Unlike the DRG review this does not move the score — there is no query
    component in scoring_configs to award or withhold, so inventing one here
    would change what every existing IP score means. The verdict is recorded
    for coaching and reporting only.
    """
    from sqlalchemy import text

    verdict = (payload.verdict or "").strip().lower()
    if verdict not in QUERY_VERDICTS:
        raise HTTPException(
            status_code=400,
            detail=f"verdict must be one of {sorted(QUERY_VERDICTS)}",
        )

    row = db.execute(text(
        "SELECT query_flag, query_reviewed FROM practice_results "
        "WHERE session_id=:s AND chart_id=:c"
    ), {"s": session_id, "c": chart_id}).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Result not found")
    if not row[0]:
        raise HTTPException(status_code=400, detail="No physician query was raised on this chart")

    _sess_batch = db.execute(text(
        "SELECT batch_id FROM practice_sessions WHERE id=:s"
    ), {"s": session_id}).fetchone()
    if _sess_batch:
        assert_batch_open(db, _sess_batch[0], "record a query decision")

    db.execute(text("""
        UPDATE practice_results SET
          query_reviewed=TRUE, query_verdict=:v, query_trainer_note=:tn,
          query_reviewed_by=:rb, query_reviewed_at=CURRENT_TIMESTAMP
        WHERE session_id=:s AND chart_id=:c
    """), {
        "v": verdict, "tn": (payload.trainer_note or None),
        "rb": payload.reviewed_by, "s": session_id, "c": chart_id,
    })
    db.commit()
    return {"reviewed": True, "verdict": verdict}


# ── Re-grade a practice session (after answer key uploaded) ──────────────────

@router.post("/practice-sessions/{session_id}/regrade")
def regrade_practice_session(session_id: int, db: Session = Depends(get_db)):
    """Re-run grading for a session — useful after an answer key is uploaded."""
    from sqlalchemy import text

    sess = db.execute(text(
        "SELECT id, specialty, status, batch_id FROM practice_sessions WHERE id=:s"
    ), {"s": session_id}).fetchone()
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found")
    if sess[2] != "submitted":
        raise HTTPException(status_code=400, detail="Session not yet submitted")

    assert_batch_open(db, sess[3], "re-grade this session")

    specialty = Specialty(sess[1])
    if _is_ed(specialty):
        raise HTTPException(status_code=400, detail="E&D sessions use rubric scoring, not auto-regrade")
    from .em_grading import _is_em as _is_em_spec
    is_em_session = _is_em_spec(specialty)

    ip_cfg_row = db.query(ScoringConfig).filter(ScoringConfig.specialty_type == "IP").first()
    op_cfg_row = db.query(ScoringConfig).filter(ScoringConfig.specialty_type == "OP").first()
    edsp_cfg_row = db.query(ScoringConfig).filter(ScoringConfig.specialty_type == "EDSP").first()
    ip_cfg = cfg_from_db(ip_cfg_row) if ip_cfg_row else DEFAULT_IP_CFG
    op_cfg = cfg_from_db(op_cfg_row) if op_cfg_row else DEFAULT_OP_CFG
    edsp_cfg = cfg_from_db(edsp_cfg_row) if edsp_cfg_row else DEFAULT_EDSP_CFG

    drafts = db.execute(text(
        "SELECT chart_id, pdx_code, pdx_poa, sdx, pcs, cpt, flagged, coder_notes, "
        "em_data, facility_level, profee_level, query_flag "
        "FROM practice_chart_drafts WHERE session_id=:s"
    ), {"s": session_id}).fetchall()

    import json
    regraded = 0
    for d in drafts:
        chart_id = d[0]
        chart = db.query(Chart).filter(Chart.id == chart_id).first()
        if not chart:
            continue
        # E/M keys live in em_answer_keys, not answer_keys
        ak_rec = None if is_em_session else \
            db.query(AnswerKey).filter(AnswerKey.chart_id == chart_id).first()
        if not is_em_session and not ak_rec:
            continue

        class _Entry:
            pass
        entry = _Entry()
        entry.chart_id = chart_id
        entry.pdx_code = d[1]
        entry.pdx_poa = d[2]
        entry.sdx = json.loads(d[3]) if isinstance(d[3], str) else (d[3] or [])
        entry.pcs = json.loads(d[4]) if isinstance(d[4], str) else (d[4] or [])
        entry.cpt = json.loads(d[5]) if isinstance(d[5], str) else (d[5] or [])
        entry.flagged = d[6]
        entry.coder_notes = d[7]
        entry.em_data = json.loads(d[8]) if isinstance(d[8], str) else (d[8] or None)
        entry.facility_level = d[9]
        entry.profee_level = d[10]
        entry.query_flag = bool(d[11])

        sub_data = {
            "pdx_code": entry.pdx_code or "",
            "pdx_poa": entry.pdx_poa or "",
            "sdx": entry.sdx, "pcs": entry.pcs, "cpt": entry.cpt,
            "facility_level": entry.facility_level or "",
            "profee_level": entry.profee_level or "",
        }
        if is_em_session:
            graded = _grade_em_entry(db, chart_id, entry.em_data)
            if graded is None:
                continue
            result_kwargs, feedback_items = graded
        else:
            result_kwargs, feedback_items = _grade_chart_for_sp(
                chart, ak_rec, sub_data, ip_cfg, op_cfg, edsp_cfg, db=db,
                drg_decision=drg_decision_for(db, session_id, chart_id))
        _upsert_practice_result(db, session_id, entry, specialty, graded=True,
                                result_kwargs=result_kwargs, feedback_items=feedback_items,
                                ak_rec=ak_rec)
        regraded += 1

    db.commit()
    return {"regraded": regraded, "session_id": session_id}


# ── E/M MDM analytics for a batch ────────────────────────────────────────────

_ELEMENTS = (("copa", "COPA"), ("dr", "Data Review"), ("risk", "Risk"))


def _avg_pct(charts, key):
    """Average of the charts that HAVE this line. None when none do."""
    vals = [c[key] for c in charts if c.get(key) is not None]
    if not vals:
        return None
    return round(sum(vals) / len(vals), 1)


def _match_pct(charts, key):
    """
    Percentage over the charts where the element could be judged.

    None, not 0 and not 100, when nothing was judged. NA is a real value here:
    a coder whose charts were all preventive has no COPA record, and reporting
    either number invents one. See the NA rule in CLAUDE.md.
    """
    judged = [c for c in charts if c.get("mdm_judged_chart")]
    if not judged:
        return None
    return round(100 * sum(1 for c in judged if c[key]) / len(judged), 1)


def _element_summary(charts: list) -> list:
    """
    How each reasoning element is judged: overstated, understated, or right.

    Counted over the charts where the element could be judged at all — a chart
    the key never levelled is not evidence either way, and putting it in the
    denominator would make every team look better the more gaps their keys have.
    """
    out = []
    for key, label in _ELEMENTS:
        deltas = [c.get(f"{key}_delta") for c in charts]
        judged = [d for d in deltas if d]
        if not judged:
            continue
        over = sum(1 for d in judged if d == "over")
        under = sum(1 for d in judged if d == "under")
        out.append({
            "element": label, "key": key,
            "judged": len(judged), "over": over, "under": under,
            "wrong": over + under,
            "error_rate": round((over + under) / len(judged) * 100, 1),
            # Which way this element is habitually misread, or None when it is
            # misread both ways equally — a precision problem, not a habit.
            "lean": None if over == under else ("over" if over > under else "under"),
        })
    out.sort(key=lambda e: -e["wrong"])
    return out


def _level_error_attribution(charts: list) -> dict:
    """
    Among the charts whose E/M LEVEL was wrong, which elements were wrong too.

    This is the "COPA drives half our level errors" figure. It is a different
    question from the element error rate: an element can be misjudged often and
    rarely move the level, because two of three components decide it.
    """
    wrong_level = [c for c in charts if c.get("em_level_match") is False]
    if not wrong_level:
        return {"level_errors": 0, "elements": []}
    rows = []
    for key, label in _ELEMENTS:
        n = sum(1 for c in wrong_level if c.get(f"{key}_delta") in ("over", "under"))
        rows.append({
            "element": label, "key": key, "count": n,
            "share": round(n / len(wrong_level) * 100, 1),
        })
    rows.sort(key=lambda r: -r["count"])
    # Charts where the level was wrong and every element was right: the code
    # was picked against sound reasoning, which is a different lesson from
    # misreading the elements.
    none_wrong = sum(1 for c in wrong_level
                     if all(c.get(f"{k}_delta") != "over"
                            and c.get(f"{k}_delta") != "under"
                            for k, _l in _ELEMENTS))
    return {"level_errors": len(wrong_level), "elements": rows,
            "reasoning_sound": none_wrong,
            "reasoning_sound_share": round(none_wrong / len(wrong_level) * 100, 1)}


def _em_breakdown(db, batch_id=None, specialty=None, from_date=None, to_date=None):
    """
    E/M MDM component scores — for one batch, or across all of them.

    Batch-only was the shape of the original tab, and it made every E/M
    question a per-batch question: no cumulative picture, no trend, nothing
    answerable about the specialty as a whole. The aggregation never needed the
    batch; only the WHERE clause did.
    """
    from sqlalchemy import text
    import json

    where = ["(pr.specialty IN ('E/M', 'ED Profee', 'ED_PROFEE'))",
             "pr.total_score IS NOT NULL"]
    params: dict = {}
    if batch_id is not None:
        where.append("ps.batch_id = :b")
        params["b"] = batch_id
    if specialty:
        where.append("pr.specialty = :sp")
        params["sp"] = specialty
    # practice_results has no date of its own — the session carries it.
    if from_date:
        where.append("ps.submitted_at >= :fd")
        params["fd"] = from_date
    if to_date:
        where.append("ps.submitted_at <= :td")
        params["td"] = to_date + "T23:59:59"

    rows = db.execute(text(f"""
        SELECT ps.coder_name, pr.chart_id, c.chart_number,
               pr.total_score, pr.pass_fail, pr.feedback,
               pr.specialty, bc.emp_id, ps.submitted_at
        FROM practice_results pr
        JOIN practice_sessions ps ON pr.session_id = ps.id
        JOIN charts c ON c.id = pr.chart_id
        LEFT JOIN batch_coders bc
               ON bc.batch_id = ps.batch_id AND bc.coder_name = ps.coder_name
        WHERE {' AND '.join(where)}
        ORDER BY ps.coder_name, c.chart_number
    """), params).fetchall()

    def _extract_pts(issue: str) -> float:
        import re
        m = re.search(r'([\d.]+)\s*\/?\s*[\d.]*\s*pts', issue)
        return float(m.group(1)) if m else 0.0

    def _extract_ak(issue: str) -> str:
        """Extract AK level from reasoning feedback like 'COPA (Moderate) — X pts'"""
        import re
        m = re.search(r'\(([^)]+)\)', issue)
        return m.group(1) if m else ""

    coder_map: dict[str, dict] = {}
    # Reasoning is worth this many points, read from the E/M scoring config
    # rather than assumed. The rule below was "< 15", hardcoded as half of an
    # assumed 30 — change the config and the count silently means something
    # else.
    ra_max = 30.0
    try:
        row = db.execute(text("SELECT reasoning_weight FROM em_scoring_configs WHERE id=1")).fetchone()
        if row and row[0]:
            ra_max = float(row[0])
    except Exception:
        pass
    ra_half = ra_max / 2

    for (coder_name, chart_id, chart_number, total_score, pass_fail, fb_raw,
         row_specialty, emp_id, submitted_at) in rows:
        try:
            fb = json.loads(fb_raw) if isinstance(fb_raw, str) else (fb_raw or [])
        except Exception:
            fb = []

        ca_items = [f for f in fb if f.get("section") == "Coding Accuracy"]
        ra_items = [f for f in fb if f.get("section") == "Reasoning Accuracy"]

        ca_total = sum(_extract_pts(f["issue"]) for f in ca_items)
        ra_total = sum(_extract_pts(f["issue"]) for f in ra_items)

        # Match on the row label, never on position: mismatch rows (patient type,
        # levelling method) are prepended to their section and would otherwise
        # shift COPA/DR/Risk by one. Label matching also repairs stored results.
        def _row(items, prefix):
            for f in items:
                if str(f.get("issue", "")).strip().upper().startswith(prefix.upper()):
                    return f
            return None

        copa_row, dr_row, risk_row = (_row(ra_items, "COPA"),
                                      _row(ra_items, "Data Review"),
                                      _row(ra_items, "Risk"))
        em_row = _row(ca_items, "E/M Level")
        copa_pts = _extract_pts(copa_row["issue"]) if copa_row else 0.0
        dr_pts   = _extract_pts(dr_row["issue"]) if dr_row else 0.0
        risk_pts = _extract_pts(risk_row["issue"]) if risk_row else 0.0

        # Derive level matches from ak_code vs coder_code
        def _matched(row):
            return bool(row) and bool(row.get("ak_code")) and row.get("ak_code") == row.get("coder_code")

        copa_match, dr_match, risk_match = _matched(copa_row), _matched(dr_row), _matched(risk_row)
        em_level_match = _matched(em_row)
        # Whether this chart was assessed on MDM at all. Preventive visits and
        # time-levelled charts are not, and a chart nobody was asked about must
        # not count towards a percentage in either direction — neither as a
        # match (which read 100%) nor as a miss (which would read 0%).
        mdm_judged_chart = bool(copa_row or dr_row or risk_row)

        # ── which ELEMENT was misjudged, and which way ───────────────────────
        #
        # A level error has a cause, and the causes are not evenly spread: COPA
        # can drive half of them while Risk drives a fifth. Reporting "level
        # wrong" without saying which element moved leaves a trainer to guess
        # what to teach, and the answer differs per team.
        #
        # Direction matters here for the same reason it does on the code:
        # overstating Risk and understating COPA both produce a wrong level and
        # need opposite corrections.
        def _delta(row):
            if not row:
                return None
            ak, sub = row.get("ak_code"), row.get("coder_code")
            if not ak or not sub:
                return None
            if ak == sub:
                return "match"
            a, b = _LEVEL_ORDER.get(sub, 0), _LEVEL_ORDER.get(ak, 0)
            if a == b:
                # Different words, same rank — "Extensive" and "High" both sit
                # at the top of their scale. Not a misjudgement.
                return "match"
            return "over" if a > b else "under"

        copa_delta, dr_delta, risk_delta = (_delta(copa_row), _delta(dr_row),
                                            _delta(risk_row))

        # "Right level, wrong reasoning" = E/M code correct but RA < threshold
        # Right level, wrong reasoning: the code is correct but under half the
        # reasoning points were earned.
        # A chart with no reasoning component cannot have wrong reasoning. Left
        # unguarded this flagged every preventive chart: ra_total is 0 because
        # nothing was assessed, which is below any threshold.
        right_code_wrong_reasoning = bool(
            ra_items and em_level_match and ra_total < ra_half)

        # What each line was worth ON THIS CHART. Not a constant: a chart with
        # no reasoning component scores its coding out of the full 100, because
        # applicable_weights folds line 2 into line 1 when line 2 is empty.
        # Without this the screen showed a points subtotal that reads as a
        # percentage — "58 pts" out of 70 looks like 58% and is really 83%.
        chart_coding_max = 100.0 - (ra_max if ra_items else 0.0)
        chart_reasoning_max = ra_max if ra_items else 0.0

        # ── does the coder's own reasoning support the level they chose? ────
        #
        # TRAINER-SIDE ONLY, and computed after grading. Put in front of a
        # coder mid-session this would be self-defeating: they would nudge one
        # element until the warning stopped, and the measurement would become
        # "can you satisfy a validator" rather than "can you code".
        #
        # It costs no marks either. COPA, Data Review, Risk and the E/M level
        # are each already scored on their own, so a coder who gets the
        # elements right and the level wrong has already lost the level's
        # marks. What this adds is the PATTERN across charts, and its
        # direction: consistently coding above what the elements support is
        # upcoding drift, consistently below is undercoding, and the two need
        # opposite conversations.
        implied = chosen = None
        if copa_row and dr_row and risk_row and em_row:
            stated = [str((r or {}).get("coder_code") or "") for r in
                      (copa_row, dr_row, risk_row)]
            if all(stated):
                implied = derive_mdm_level(*stated)
            chosen = em_code_to_level(str(em_row.get("coder_code") or ""))
        consistency = None
        if implied and chosen:
            if implied == chosen:
                consistency = "consistent"
            else:
                consistency = ("above" if _LEVEL_ORDER.get(chosen, 0)
                               > _LEVEL_ORDER.get(implied, 0) else "below")

        chart_entry = {
            "chart_id": chart_id, "chart_number": chart_number,
            # None where the coder did not state all three elements, or chose a
            # code that carries no MDM level (99211 is a nurse visit). Absent
            # is not the same as consistent and must not be counted as one.
            "mdm_consistency": consistency,
            "mdm_implied": implied, "mdm_chosen": chosen,
            "total_score": total_score, "pass_fail": pass_fail,
            "coding_accuracy": round(ca_total, 1), "reasoning_accuracy": round(ra_total, 1),
            "copa_pts": round(copa_pts, 1), "dr_pts": round(dr_pts, 1), "risk_pts": round(risk_pts, 1),
            "copa_match": copa_match, "dr_match": dr_match, "risk_match": risk_match,
            "copa_delta": copa_delta, "dr_delta": dr_delta, "risk_delta": risk_delta,
            "em_level_match": em_level_match,
            "right_code_wrong_reasoning": right_code_wrong_reasoning,
            "mdm_judged_chart": mdm_judged_chart,
            "coding_max": chart_coding_max,
            "reasoning_max": chart_reasoning_max,
            # The chart's own score for each line. Averaging these is the only
            # honest way to combine charts whose lines are worth different
            # amounts: a preventive chart scores coding out of 100 and a
            # time-levelled one out of 70, so averaging the POINTS and dividing
            # by an averaged maximum produces a number belonging to no chart.
            "coding_pct": (round(100 * ca_total / chart_coding_max, 1)
                           if chart_coding_max else None),
            "reasoning_pct": (round(100 * ra_total / chart_reasoning_max, 1)
                              if chart_reasoning_max else None),
        }
        # emp_id is the coder identity everywhere else. Keyed on the typed
        # name, one person entered two ways became two coders here — and on a
        # per-coder table that reads as two people each doing half the work.
        cid = emp_id or coder_name
        chart_entry["specialty"] = row_specialty
        if cid not in coder_map:
            coder_map[cid] = {"coder_id": cid, "coder_name": coder_name,
                              "emp_id": emp_id, "charts": []}
        coder_map[cid]["charts"].append(chart_entry)

    # Build per-coder summaries
    coder_summaries = []
    for cid, data in coder_map.items():
        charts = data["charts"]
        n = len(charts)
        coder_summaries.append({
            "coder_id": cid,
            "coder_name": data["coder_name"],
            "emp_id": data["emp_id"],
            "chart_count": n,
            "avg_total": round(sum(c["total_score"] for c in charts) / n, 1),
            "avg_coding_accuracy": round(sum(c["coding_accuracy"] for c in charts) / n, 1),
            "avg_reasoning_accuracy": round(sum(c["reasoning_accuracy"] for c in charts) / n, 1),
            "coding_score": _avg_pct(charts, "coding_pct"),
            "reasoning_score": _avg_pct(charts, "reasoning_pct"),
            # How many charts had a reasoning line at all, so the
            # reasoning figure ships its denominator.
            "reasoning_charts": sum(1 for c in charts if c["reasoning_max"]),
            # Counted over the charts where it could be judged, not over all —
            # a coder who left elements blank must not read as consistent.
            "mdm_judged": sum(1 for c in charts if c["mdm_consistency"]),
            "mdm_consistent": sum(1 for c in charts if c["mdm_consistency"] == "consistent"),
            "mdm_above": sum(1 for c in charts if c["mdm_consistency"] == "above"),
            "mdm_below": sum(1 for c in charts if c["mdm_consistency"] == "below"),
            "copa_pct": _match_pct(charts, "copa_match"),
            "dr_pct": _match_pct(charts, "dr_match"),
            "risk_pct": _match_pct(charts, "risk_match"),
            # How many of this coder's charts were graded on MDM at all, so the
            # three figures above ship their denominator rather than floating.
            "mdm_charts": sum(1 for c in charts if c.get("mdm_judged_chart")),
            "em_level_pct": round(100 * sum(1 for c in charts if c["em_level_match"]) / n, 1),
            "right_code_wrong_reasoning_count": sum(1 for c in charts if c["right_code_wrong_reasoning"]),
            "pass_count": sum(1 for c in charts if c["pass_fail"] == "PASS"),
        })

    all_charts = [c for data in coder_map.values() for c in data["charts"]]
    n_all = len(all_charts) or 1
    team = {
        "chart_count": n_all,
        "avg_total": round(sum(c["total_score"] for c in all_charts) / n_all, 1),
        "avg_coding_accuracy": round(sum(c["coding_accuracy"] for c in all_charts) / n_all, 1),
        "avg_reasoning_accuracy": round(sum(c["reasoning_accuracy"] for c in all_charts) / n_all, 1),
        "coding_score": _avg_pct(all_charts, "coding_pct"),
        "reasoning_score": _avg_pct(all_charts, "reasoning_pct"),
        # How many charts had a reasoning line at all, so the
        # reasoning figure ships its denominator.
        "reasoning_charts": sum(1 for c in all_charts if c["reasoning_max"]),
        # ── where the reasoning goes wrong, and what it costs ───────────────
        #
        # Two different questions, and a trainer needs both:
        #
        #   elements     of the charts where this element could be judged, how
        #                often it was overstated or understated. The team's
        #                habit, whether or not the level ended up wrong.
        #   attribution  of the charts where the LEVEL was wrong, how often
        #                each element was also wrong. What actually drives the
        #                errors — and the shares are rarely even.
        #
        # Attribution shares do not sum to 100: two elements can be wrong on
        # one chart, and the 2-of-3 rule means one wrong element often moves
        # nothing at all.
        "elements": _element_summary(all_charts),
        "attribution": _level_error_attribution(all_charts),
        "copa_pct": _match_pct(all_charts, "copa_match"),
        "dr_pct": _match_pct(all_charts, "dr_match"),
        "risk_pct": _match_pct(all_charts, "risk_match"),
        "mdm_charts": sum(1 for c in all_charts if c.get("mdm_judged_chart")),
        "em_level_pct": round(100 * sum(1 for c in all_charts if c["em_level_match"]) / n_all, 1),
        "right_code_wrong_reasoning_count": sum(1 for c in all_charts if c["right_code_wrong_reasoning"]),
        # Team-level MDM consistency, over the charts where it could be judged.
        "mdm_judged": sum(1 for c in all_charts if c["mdm_consistency"]),
        "mdm_consistent": sum(1 for c in all_charts if c["mdm_consistency"] == "consistent"),
        "mdm_above": sum(1 for c in all_charts if c["mdm_consistency"] == "above"),
        "mdm_below": sum(1 for c in all_charts if c["mdm_consistency"] == "below"),
        "pass_count": sum(1 for c in all_charts if c["pass_fail"] == "PASS"),
    }

    # Which of the three reasoning components is weakest. The three percentages
    # are already on screen; naming the lowest is the step a reader would take
    # next, and it is the thing a session gets built around.
    weakest = None
    if all_charts and team["mdm_charts"]:
        # Only where MDM was judged. With no MDM charts the three figures are
        # None, and naming a "weakest" among three absences is invention.
        comps = [("COPA", team["copa_pct"]), ("Data Review", team["dr_pct"]),
                 ("Risk", team["risk_pct"])]
        comps = [c for c in comps if c[1] is not None]
        comps.sort(key=lambda x: x[1])
        if comps and comps[0][1] < comps[-1][1]:
            weakest = {"component": comps[0][0], "match_pct": comps[0][1],
                       "strongest": comps[-1][0], "strongest_pct": comps[-1][1]}

    return {
        "team": team,
        "coders": sorted(coder_summaries, key=lambda x: x["avg_total"], reverse=True),
        "has_data": len(all_charts) > 0,
        "weakest_component": weakest,
        # Both specialties share this structure, so a cumulative view can hold
        # a mix — the reader needs to know which.
        "specialties": sorted({c.get("specialty") for c in all_charts if c.get("specialty")}),
        # Points are hard to compare without their maximum.
        "reasoning_max": ra_max,
        "pass_threshold": _em_pass_threshold(db),
    }


def _em_pass_threshold(db) -> int:
    from sqlalchemy import text
    try:
        row = db.execute(text("SELECT pass_threshold FROM em_scoring_configs WHERE id=1")).fetchone()
        if row and row[0]:
            return int(row[0])
    except Exception:
        pass
    return 80


@router.get("/practice-sessions/batch/{batch_id}/em-breakdown")
def batch_em_breakdown(batch_id: int, db: Session = Depends(get_db)):
    """One batch — the drilldown behind a batch."""
    return _em_breakdown(db, batch_id=batch_id)


@router.get("/analytics/em-mdm")
def em_mdm_cumulative(
    specialty: Optional[str] = None, from_date: Optional[str] = None,
    to_date: Optional[str] = None, db: Session = Depends(get_db),
):
    """
    E/M MDM across every batch, honouring the page filters.

    The tab could only ever answer per-batch questions because its only entry
    point was a batch id. Nothing about the aggregation required that — the
    batch was in the WHERE clause, not the maths.
    """
    return _em_breakdown(db, batch_id=None, specialty=specialty,
                         from_date=from_date, to_date=to_date)


@router.get("/practice-sessions/{session_id}/coder-report.pdf")
def practice_session_coder_report_pdf(session_id: int, db: Session = Depends(get_db)):
    """
    Performance report for one coder scoped to a single practice session.

    Session-scoped rather than date-scoped on purpose: the analytics date filter
    is day-granularity, so it cannot separate two sessions run on the same day.
    """
    import io
    from sqlalchemy import text
    from fastapi.responses import StreamingResponse
    from services.pdf_report_service import generate_coder_report_pdf
    from .analytics import build_coder_summary

    sess = db.execute(text(
        "SELECT batch_id, coder_name, specialty, submitted_at, status "
        "FROM practice_sessions WHERE id=:s"
    ), {"s": session_id}).fetchone()
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found")

    batch_id, coder_name, specialty_str, submitted_at, status = sess
    if status != "submitted":
        raise HTTPException(status_code=400, detail="Session not yet submitted")

    chart_rows = db.execute(text(
        "SELECT chart_id FROM practice_results WHERE session_id=:s"
    ), {"s": session_id}).fetchall()
    chart_ids = [r[0] for r in chart_rows]
    if not chart_ids:
        raise HTTPException(status_code=404, detail="No graded charts in this session")

    results = (db.query(GradingResult)
               .filter(GradingResult.batch_id == batch_id,
                       GradingResult.coder_name == coder_name,
                       GradingResult.chart_id.in_(chart_ids))
               .all())
    summary = build_coder_summary(results, coder_name, db)
    if not summary:
        raise HTTPException(status_code=404, detail="No graded results for this session")

    batch = db.query(Batch).filter(Batch.id == batch_id).first()
    scope_bits = [f"Session #{session_id}"]
    if batch:
        scope_bits.append(batch.name)
    scope_bits.append(specialty_str or "")
    scope_label = "Scope: " + "  |  ".join(b for b in scope_bits if b)
    period_label = f"Submitted: {submitted_at}" if submitted_at else None

    pdf_bytes = generate_coder_report_pdf(coder_name, summary,
                                          period_label=period_label,
                                          scope_label=scope_label)
    safe_name = (coder_name or "coder").replace(" ", "_")
    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition":
                 f"attachment; filename={safe_name}_Session{session_id}_Report.pdf"},
    )
