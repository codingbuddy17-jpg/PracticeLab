"""
Per-chart grading for in-browser practice sessions.

Lifted out of self_practice.py when that module was retired — the function was
never self-practice-specific, it just happened to live there, and
practice_sessions.py depends on it for every submit and re-grade.
"""
from dataclasses import replace

from services.grading_engine import (
    _half_up,
    grade_ip, grade_op, finalize_ip,
    compute_dpo_ip, compute_dpo_op,
    IPAnswerKey, OPAnswerKey, IPSubmission, OPSubmission,
)
from .shared import IP_SPECIALTIES, _uses_pointers, _uses_dpo, _is_single_path, _is_dx_only


def _empty_dpo_fields():
    return {
        "dpo_dx_accuracy": None,
        "dpo_poa_accuracy": None,
        "dpo_proc_accuracy": None,
        "dpo_overall_accuracy": None,
        "dpo_dx_correct": None, "dpo_dx_total": None,
        "dpo_poa_correct": None, "dpo_poa_total": None,
        "dpo_proc_correct": None, "dpo_proc_total": None,
    }


def _dpo_fields(dpo, include_poa: bool):
    return {
        "dpo_dx_accuracy": dpo.dx.accuracy,
        "dpo_poa_accuracy": dpo.poa.accuracy if include_poa else None,
        "dpo_proc_accuracy": dpo.proc.accuracy,
        "dpo_overall_accuracy": dpo.overall_accuracy,
        "dpo_dx_correct": dpo.dx.opportunities - dpo.dx.defects,
        "dpo_dx_total": dpo.dx.opportunities,
        "dpo_poa_correct": dpo.poa.opportunities - dpo.poa.defects if include_poa else 0,
        "dpo_poa_total": dpo.poa.opportunities if include_poa else 0,
        "dpo_proc_correct": dpo.proc.opportunities - dpo.proc.defects,
        "dpo_proc_total": dpo.proc.opportunities,
    }


def _grade_chart_for_sp(chart, ak_rec, sub_data, ip_cfg, op_cfg, edsp_cfg=None, db=None,
                        drg_decision=None):
    """Grade a single chart submission, return (result_kwargs, feedback_items).

    drg_decision ("correct" / "wrong" / None) is the trainer's recorded DRG
    call for this chart, applied every time the chart is graded so a re-grade
    can never drop it. Ignored outside inpatient.
    """
    is_ip = chart.specialty in IP_SPECIALTIES
    feedback_items = []

    if _is_single_path(chart.specialty):
        from services.grading_engine import (
            grade_ed_single_path, EDSinglePathAnswerKey, EDSinglePathSubmission,
            DEFAULT_EDSP_CFG,
        )
        edsp_cfg = edsp_cfg or DEFAULT_EDSP_CFG
        # Extra codes cost what they cost on an inpatient chart: one rule.
        edsp_cfg = replace(edsp_cfg, extra_code_points=ip_cfg.extra_code_points,
                           extra_code_cap=ip_cfg.extra_code_cap)
        ak = EDSinglePathAnswerKey(
            pdx_code=ak_rec.pdx_code or "",
            sdx=ak_rec.sdx or [],
            cpt=ak_rec.cpt or [],
            facility_level=ak_rec.facility_level or "",
            profee_level=ak_rec.profee_level or "",
        )
        s = EDSinglePathSubmission(
            pdx_code=sub_data.get("pdx_code", ""),
            sdx=sub_data.get("sdx", []),
            cpt=sub_data.get("cpt", []),
            facility_level=sub_data.get("facility_level", "") or "",
            profee_level=sub_data.get("profee_level", "") or "",
        )
        res = grade_ed_single_path(ak, s, edsp_cfg)
        for fb in res.feedback:
            # `detail` carries what the codes alone cannot say: which POA
            # values differed, and how many extra codes were submitted. It was
            # dropped here, so a Wrong_POA finding reached the screen as the
            # same code twice with no indication of what was wrong with it, and
            # an Over_coded finding as two dashes.
            feedback_items.append({"section": fb.section, "issue": fb.issue_type,
                                   "ak_code": fb.ak_code, "coder_code": fb.coder_code,
                                   "detail": fb.detail})
        from services.grading_engine import compute_dpo_ed_single_path
        dpo = compute_dpo_ed_single_path(ak, s, edsp_cfg.overcoding_penalty)
        result = {
            "weighted_score": res.total_score,
            "pass_fail": res.pass_fail,
            "facility_level_ok": res.facility_level_ok,
            "profee_level_ok": res.profee_level_ok,
            "pdx_score": res.pdx_score, "sdx_score": res.sdx_score,
            "cpt_score": res.cpt_score, "pcs_score": None,
        }
        result.update(_dpo_fields(dpo, include_poa=False))
        return result, feedback_items

    if is_ip:
        from services.poa_exempt import exempt_among
        ak = IPAnswerKey(
            pdx_code=ak_rec.pdx_code or "",
            pdx_poa=ak_rec.pdx_poa or "",
            sdx=ak_rec.sdx or [],
            pcs=ak_rec.pcs or [],
            poa_exempt=exempt_among(db, [ak_rec.pdx_code] + [x.get("code") for x in (ak_rec.sdx or [])]),
        )
        s = IPSubmission(
            pdx_code=sub_data.get("pdx_code", ""),
            pdx_poa=sub_data.get("pdx_poa", ""),
            sdx=sub_data.get("sdx", []),
            pcs=sub_data.get("pcs", []),
        )
        res = grade_ip(ak, s, ip_cfg)
        # One scale, out of 100, DRG included. Before this the stored score
        # left DRG out and stretched the codes to 100, while a reviewed chart
        # stored codes + DRG — two scales side by side, which ranked a coder
        # whose DRG was judged wrong above one whose DRG was right.
        fin = finalize_ip(res, drg_decision, ip_cfg.pass_threshold)
        for fb in res.feedback:
            # `detail` carries what the codes alone cannot say: which POA
            # values differed, and how many extra codes were submitted. It was
            # dropped here, so a Wrong_POA finding reached the screen as the
            # same code twice with no indication of what was wrong with it, and
            # an Over_coded finding as two dashes.
            feedback_items.append({"section": fb.section, "issue": fb.issue_type,
                                   "ak_code": fb.ak_code, "coder_code": fb.coder_code,
                                   "detail": fb.detail})
        result = {
            "weighted_score": fin["total_score"],      # None while DRG is pending
            "pass_fail": fin["pass_fail"],
            "drg_flag": bool(res.drg_flag),
            "drg_pending": fin["drg_pending"],
            "drg_score": fin["drg_score"],
            "drg_weight": fin["drg_weight"],
            "pdx_score": fin["pdx_score"], "sdx_score": fin["sdx_score"],
            "pcs_score": fin["pcs_score"], "cpt_score": None,
            "sdx_applies": fin["sdx_applies"], "pcs_applies": fin["pcs_applies"],
            "sdx_deduction": fin["sdx_deduction"], "pcs_deduction": fin["pcs_deduction"],
        }
        # Gated for the same reason the OP branch below is. Every specialty that
        # reaches here is currently a DPO specialty, so this changes nothing
        # today — but an addition to IP_SPECIALTIES that is not a DPO specialty
        # would otherwise start emitting DPO figures silently.
        if _uses_dpo(chart.specialty):
            dpo = compute_dpo_ip(ak, s, ip_cfg.overcoding_penalty)
            result.update(_dpo_fields(dpo, include_poa=True))
        return result, feedback_items
    else:
        ak = OPAnswerKey(
            pdx_code=ak_rec.pdx_code or "",
            sdx=ak_rec.sdx or [],
            cpt=ak_rec.cpt or [],
        )
        s = OPSubmission(
            pdx_code=sub_data.get("pdx_code", ""),
            sdx=sub_data.get("sdx", []),
            cpt=sub_data.get("cpt", []),
        )
        # Diagnosis-only work (ancillary/radiology — CPTs are auto-coded upstream)
        # must not borrow the OP config: grade_op awards the FULL cpt_weight when
        # the key has no CPTs and the coder entered none, which would hand every
        # chart a free 50-point floor and make the pass threshold meaningless.
        # Renormalise onto Dx alone instead.
        dx_only = _is_dx_only(chart.specialty)
        # Extra codes cost what they cost on an inpatient chart: one rule.
        op_cfg = replace(op_cfg, extra_code_points=ip_cfg.extra_code_points,
                         extra_code_cap=ip_cfg.extra_code_cap)
        if dx_only:
            op_cfg = replace(op_cfg, pdx_weight=50, sdx_weight=50, cpt_weight=0)

        # Professional claims (Surgery, ED Profee, E/M) carry diagnosis pointers
        res = grade_op(ak, s, op_cfg, check_pointers=_uses_pointers(chart.specialty))
        score = res.pdx_score + res.sdx_score + (res.cpt_score or 0)
        total_possible = op_cfg.pdx_weight + op_cfg.sdx_weight + op_cfg.cpt_weight
        pct = _half_up(score / total_possible * 100) if total_possible else 0
        passed = pct >= op_cfg.pass_threshold
        for fb in res.feedback:
            # `detail` carries what the codes alone cannot say: which POA
            # values differed, and how many extra codes were submitted. It was
            # dropped here, so a Wrong_POA finding reached the screen as the
            # same code twice with no indication of what was wrong with it, and
            # an Over_coded finding as two dashes.
            feedback_items.append({"section": fb.section, "issue": fb.issue_type,
                                   "ak_code": fb.ak_code, "coder_code": fb.coder_code,
                                   "detail": fb.detail})
        result = {
            "weighted_score": pct,
            "pass_fail": "PASS" if passed else "FAIL",
            "pdx_score": res.pdx_score, "sdx_score": res.sdx_score,
            "pcs_score": None, "cpt_score": res.cpt_score,
        }
        if _uses_dpo(chart.specialty):
            dpo = compute_dpo_op(ak, s, op_cfg.overcoding_penalty)
            result.update(_dpo_fields(dpo, include_poa=False))
        else:
            result.update(_empty_dpo_fields())
        return result, feedback_items


# ── Re-grading after an answer key changes ───────────────────────────────────

def chart_regrade_impact(db, chart_id: int) -> dict:
    """
    What would be affected if this chart's answer key changed.

    Shown to the trainer BEFORE they commit an edit — discovering that a key
    change rewrote two closed batches after the fact is much worse than being
    told first.
    """
    from sqlalchemy import text
    from models import GradingResult, Batch, BatchStatus

    rows = (db.query(GradingResult, Batch)
            .join(Batch, GradingResult.batch_id == Batch.id)
            .filter(GradingResult.chart_id == chart_id)
            .all())

    batches, coders, closed, drg_locked = {}, set(), 0, 0
    for gr, b in rows:
        if b.id not in batches:
            batches[b.id] = {"batch_id": b.id, "name": b.name,
                             "status": b.status.value if hasattr(b.status, "value") else str(b.status),
                             "results": 0}
            if b.status == BatchStatus.CLOSED:
                closed += 1
        batches[b.id]["results"] += 1
        coders.add(gr.coder_name)
        # Trainer judgements are not derived from the key and must survive
        if gr.drg_reviewed and gr.drg_override is not None:
            drg_locked += 1

    released = db.execute(text("""
        SELECT COUNT(*) FROM practice_results pr
        JOIN practice_sessions ps ON ps.id = pr.session_id
        JOIN batches b ON b.id = ps.batch_id
        WHERE pr.chart_id = :c
          AND (ps.show_results_to_coder = TRUE OR b.results_released_at IS NOT NULL)
    """), {"c": chart_id}).fetchone()
    released_count = (released[0] if released else 0) or 0

    return {
        "total_results": len(rows),
        "coders_affected": len(coders),
        "batches": list(batches.values()),
        "closed_batches": closed,
        "drg_decisions_preserved": drg_locked,
        "released_to_coders": released_count,
        "blocked": closed > 0,
    }


def regrade_chart_everywhere(db, chart_id: int, ip_cfg, op_cfg, edsp_cfg=None,
                             include_closed: bool = False) -> dict:
    """
    Re-grade every submitted practice result for one chart after its key changed.

    Preserves trainer decisions — DRG overrides and ED rubric scores are human
    judgements, not derived from the answer key, so they are restored after the
    automatic pass rather than recomputed.

    Writes through practice_results, which mirrors into grading_results, so
    analytics and both PDF reports pick the new numbers up with no extra work.
    """
    from sqlalchemy import text
    from models import Chart, AnswerKey, Batch, BatchStatus

    chart = db.query(Chart).filter(Chart.id == chart_id).first()
    if not chart:
        return {"regraded": 0, "skipped_closed": 0, "sessions": 0}
    from .em_grading import _is_em
    if _is_em(chart.specialty):
        # E/M keys live in em_answer_keys and use the MDM engine. Before
        # CR-013-Dec this returned here, so an edited E/M key left every result
        # already graded on the old key while later submits used the new one.
        return _regrade_em_chart(db, chart_id, include_closed)
    ak_rec = db.query(AnswerKey).filter(AnswerKey.chart_id == chart_id).first()
    if not ak_rec:
        return {"regraded": 0, "skipped_closed": 0, "sessions": 0}

    rows = db.execute(text("""
        SELECT ps.id, ps.batch_id, ps.coder_name, ps.specialty
        FROM practice_results pr
        JOIN practice_sessions ps ON ps.id = pr.session_id
        WHERE pr.chart_id = :c AND ps.status = 'submitted'
    """), {"c": chart_id}).fetchall()

    regraded = skipped = 0
    for session_id, batch_id, coder_name, _spec in rows:
        batch = db.query(Batch).filter(Batch.id == batch_id).first()
        if batch and batch.status == BatchStatus.CLOSED and not include_closed:
            skipped += 1
            continue
        if regrade_practice_chart(db, session_id, chart, ak_rec, ip_cfg, op_cfg, edsp_cfg) is not None:
            regraded += 1

    db.commit()
    return {"regraded": regraded, "skipped_closed": skipped, "sessions": len(rows)}


def _regrade_em_chart(db, chart_id: int, include_closed: bool) -> dict:
    """
    The E/M half of regrade_chart_everywhere: every submitted result on this
    chart, re-graded on its current E/M key with the coder's stored entry.

    Closed batches are skipped unless the trainer chose to rewrite them, the
    same rule the IP/OP path follows.
    """
    from sqlalchemy import text
    from models import Batch, BatchStatus

    rows = db.execute(text("""
        SELECT ps.id, ps.batch_id, ps.specialty
        FROM practice_results pr
        JOIN practice_sessions ps ON ps.id = pr.session_id
        WHERE pr.chart_id = :c AND ps.status = 'submitted'
    """), {"c": chart_id}).fetchall()
    batches = {b.id: b for b in db.query(Batch).filter(
        Batch.id.in_({r[1] for r in rows} or {-1})).all()}

    regraded = skipped = 0
    for session_id, batch_id, spec in rows:
        batch = batches.get(batch_id)
        if batch and batch.status == BatchStatus.CLOSED and not include_closed:
            skipped += 1
            continue
        if regrade_em_result(db, session_id, chart_id, spec) is not _NOT_GRADED:
            regraded += 1

    db.commit()
    return {"regraded": regraded, "skipped_closed": skipped, "sessions": len(rows)}


_NOT_GRADED = object()


def regrade_em_result(db, session_id: int, chart_id: int, spec: str):
    """
    Re-grade ONE submitted E/M or ED Profee result from the coder's stored
    entry; returns the new total, or _NOT_GRADED when there is no entry or no
    key. Writes, does not commit. Shared by the chart-wide re-grade and the
    rules re-score, so a result re-graded either way is stored identically.
    """
    import json
    from sqlalchemy import text
    from models import Specialty
    from .practice_sessions import _upsert_practice_result, _grade_em_entry

    # The same columns the one-session re-grade reads.
    draft = db.execute(text("""
        SELECT em_data, pdx_code, pdx_poa, sdx, pcs, cpt, flagged, coder_notes,
               facility_level, profee_level, query_flag
        FROM practice_chart_drafts WHERE session_id=:s AND chart_id=:c
    """), {"s": session_id, "c": chart_id}).fetchone()
    if not draft:
        return _NOT_GRADED

    def _j(v):
        return json.loads(v) if isinstance(v, str) else (v or [])

    em_data = json.loads(draft[0]) if isinstance(draft[0], str) else (draft[0] or None)
    graded = _grade_em_entry(db, chart_id, em_data)
    if graded is None:          # key deleted meanwhile: nothing to grade against
        return _NOT_GRADED

    class _Entry:
        pass
    entry = _Entry()
    entry.chart_id = chart_id
    entry.em_data = em_data
    entry.pdx_code, entry.pdx_poa = draft[1], draft[2]
    entry.sdx, entry.pcs, entry.cpt = _j(draft[3]), _j(draft[4]), _j(draft[5])
    entry.flagged, entry.coder_notes = draft[6], draft[7]
    entry.facility_level, entry.profee_level = draft[8], draft[9]
    entry.query_flag = bool(draft[10])
    result_kwargs, feedback_items = graded
    _upsert_practice_result(db, session_id, entry, Specialty(spec), graded=True,
                            result_kwargs=result_kwargs, feedback_items=feedback_items,
                            ak_rec=None)
    return result_kwargs.get("weighted_score")


# ── One chart, one session ───────────────────────────────────────────────────

def drg_decision_for(db, session_id: int, chart_id: int):
    """The trainer's recorded DRG call for this chart: "correct", "wrong" or None."""
    from sqlalchemy import text
    row = db.execute(text(
        "SELECT drg_reviewed, drg_override FROM practice_results "
        "WHERE session_id=:s AND chart_id=:c"
    ), {"s": session_id, "c": chart_id}).fetchone()
    if not row or not row[0]:
        return None
    return {"Y": "wrong", "N": "correct"}.get((row[1] or "").strip().upper())


def regrade_practice_chart(db, session_id: int, chart, ak_rec, ip_cfg, op_cfg, edsp_cfg=None):
    """
    Grade one submitted chart again from the coder's saved codes.

    The one place a stored result is recomputed — a key edit, a DRG decision
    and the one-time re-grade all come through here — so the trainer's DRG
    decision is applied every time rather than restored afterwards. Returns
    the result dict, or None when nothing was saved for this chart.
    """
    import json
    from sqlalchemy import text
    from .practice_sessions import _upsert_practice_result

    draft = db.execute(text("""
        SELECT pdx_code, pdx_poa, sdx, pcs, cpt, flagged, coder_notes,
               facility_level, profee_level, query_flag
        FROM practice_chart_drafts WHERE session_id=:s AND chart_id=:c
    """), {"s": session_id, "c": chart.id}).fetchone()
    if not draft:
        return None

    def _j(v):
        return json.loads(v) if isinstance(v, str) else (v or [])

    class _Entry:
        pass
    entry = _Entry()
    entry.chart_id = chart.id
    entry.pdx_code, entry.pdx_poa = draft[0], draft[1]
    entry.sdx, entry.pcs, entry.cpt = _j(draft[2]), _j(draft[3]), _j(draft[4])
    entry.flagged, entry.coder_notes = draft[5], draft[6]
    entry.facility_level, entry.profee_level = draft[7], draft[8]
    # _upsert_practice_result writes query_flag. Leaving it off this entry
    # made every IP/OP/ED key edit with graded work behind it raise
    # AttributeError, so the edit was refused and nothing was re-graded.
    entry.query_flag = bool(draft[9])

    sub_data = {
        "pdx_code": entry.pdx_code or "", "pdx_poa": entry.pdx_poa or "",
        "sdx": entry.sdx, "pcs": entry.pcs, "cpt": entry.cpt,
        "facility_level": entry.facility_level or "",
        "profee_level": entry.profee_level or "",
    }
    result_kwargs, feedback_items = _grade_chart_for_sp(
        chart, ak_rec, sub_data, ip_cfg, op_cfg, edsp_cfg, db=db,
        drg_decision=drg_decision_for(db, session_id, chart.id))
    _upsert_practice_result(db, session_id, entry, chart.specialty, graded=True,
                            result_kwargs=result_kwargs, feedback_items=feedback_items,
                            ak_rec=ak_rec)
    return result_kwargs


def apply_drg_decision(db, session_id: int, chart_id: int, drg_error: bool, reviewer: str) -> dict:
    """
    Record the trainer's DRG call and re-score the chart from its sections.

    Both DRG review screens come here, so they cannot disagree. Changing a
    decision is allowed and logged: re-grading from the sections makes a repeat
    harmless, where the old path adjusted the stored total each time and a
    second click compounded (67 -> 80 -> 88).
    """
    from datetime import datetime
    from sqlalchemy import text
    from models import Chart, AnswerKey, GradingResult, ScoringConfig
    from services.grading_engine import (
        cfg_from_db, DEFAULT_IP_CFG, DEFAULT_OP_CFG, DEFAULT_EDSP_CFG)
    from services import session_events

    reviewer = (reviewer or "").strip() or "Trainer"
    sess = db.execute(text(
        "SELECT batch_id, coder_name FROM practice_sessions WHERE id=:s"
    ), {"s": session_id}).fetchone()
    before = drg_decision_for(db, session_id, chart_id)
    override = "Y" if drg_error else "N"
    db.execute(text("""
        UPDATE practice_results SET drg_reviewed=TRUE, drg_override=:o,
               drg_reviewed_by=:rb, drg_reviewed_at=CURRENT_TIMESTAMP
        WHERE session_id=:s AND chart_id=:c
    """), {"o": override, "rb": reviewer, "s": session_id, "c": chart_id})
    gr = None
    if sess:
        gr = (db.query(GradingResult)
              .filter(GradingResult.batch_id == sess[0],
                      GradingResult.coder_name == sess[1],
                      GradingResult.chart_id == chart_id).first())
        if gr:
            gr.drg_reviewed = True
            gr.drg_override = override
            gr.drg_reviewed_by = reviewer
            gr.drg_reviewed_at = datetime.utcnow()

    def _cfg(kind, default):
        row = db.query(ScoringConfig).filter(ScoringConfig.specialty_type == kind).first()
        return cfg_from_db(row) if row else default

    chart = db.query(Chart).filter(Chart.id == chart_id).first()
    ak_rec = db.query(AnswerKey).filter(AnswerKey.chart_id == chart_id).first()
    res = None
    if chart and ak_rec:
        res = regrade_practice_chart(db, session_id, chart, ak_rec,
                                     _cfg("IP", DEFAULT_IP_CFG), _cfg("OP", DEFAULT_OP_CFG),
                                     _cfg("EDSP", DEFAULT_EDSP_CFG))

    if res is None and gr is not None:
        # Nothing saved to re-grade from (a result that predates in-browser
        # practice): its section points are already on the 100-point scale,
        # so DRG is added to them as it always was.
        from services.grading_engine import finalize_ip_score
        from models import PassFail
        ip_cfg = _cfg("IP", DEFAULT_IP_CFG)
        total, pf, drg_score = finalize_ip_score(
            gr.pdx_score or 0, gr.sdx_score or 0, gr.pcs_score or 0, drg_error,
            drg_weight=ip_cfg.drg_weight, pass_threshold=ip_cfg.pass_threshold)
        gr.total_score, gr.pass_fail, gr.drg_score = total, PassFail(pf), drg_score
        db.execute(text("UPDATE practice_results SET total_score=:t, pass_fail=:p "
                        "WHERE session_id=:s AND chart_id=:c"),
                   {"t": total, "p": pf, "s": session_id, "c": chart_id})

    after = "wrong" if drg_error else "correct"
    if sess and sess[0] is not None:
        num = chart.chart_number if chart else chart_id
        detail = (f"Chart {num}: DRG {after}" if before is None
                  else f"Chart {num}: DRG changed from {before} to {after}")
        session_events.record(db, "practicelab", sess[0], "drg_decision",
                              actor=reviewer, session_id=session_id,
                              person=sess[1], details=detail)
    db.flush()
    total = res.get("weighted_score") if res else (gr.total_score if gr else None)
    pf = res.get("pass_fail") if res else (
        getattr(gr.pass_fail, "value", gr.pass_fail) if gr else None)
    return {"reviewed": True, "drg_error": drg_error, "changed": before is not None and before != after,
            "total_score": total, "pass_fail": pf}


def regrade_all_ip(db, include_closed: bool = False, apply: bool = False) -> dict:
    """
    Re-score every submitted inpatient result on the current scoring rules.

    Run once after the one-scale change, and again whenever the inpatient
    scoring settings change and old results should follow. Closed batches are
    left alone unless include_closed. With apply=False nothing is written:
    the same work runs and is rolled back, so the preview and the real run
    cannot disagree.

    Summarised per batch, not per person — a batch of hundreds would otherwise
    return hundreds of rows to a screen that only needs the totals.
    """
    return _regrade_coded(db, sorted(s.value for s in IP_SPECIALTIES), include_closed, apply)


# The OP family and ED Single Path: every specialty scored by grade_op or
# grade_ed_single_path on the shared rules (CR-021). ED Profee grades on the
# E/M path, and Edits/Denials are not in this scope.
OP_RESCORE_VALUES = ["Ancillary", "ED Facility", "ED Single Path", "SDS", "Surgery"]


def regrade_all_op(db, include_closed: bool = False, apply: bool = False) -> dict:
    """The OP-family and ED Single Path twin of regrade_all_ip."""
    return _regrade_coded(db, OP_RESCORE_VALUES, include_closed, apply)


def _regrade_coded(db, values: list, include_closed: bool, apply: bool) -> dict:
    from sqlalchemy import text
    from models import Chart, AnswerKey, Batch, BatchStatus, ScoringConfig
    from services.grading_engine import (
        cfg_from_db, DEFAULT_IP_CFG, DEFAULT_OP_CFG, DEFAULT_EDSP_CFG)

    def _cfg(kind, default):
        row = db.query(ScoringConfig).filter(ScoringConfig.specialty_type == kind).first()
        return cfg_from_db(row) if row else default
    ip_cfg = _cfg("IP", DEFAULT_IP_CFG)
    op_cfg, edsp_cfg = _cfg("OP", DEFAULT_OP_CFG), _cfg("EDSP", DEFAULT_EDSP_CFG)

    # practice_results.specialty holds the enum VALUE ("IP-DRG"); charts hold
    # the enum NAME, so a raw comparison against charts matches nothing.
    params = {f"sp{i}": v for i, v in enumerate(values)}
    rows = db.execute(text(
        "SELECT pr.session_id, pr.chart_id, pr.total_score, ps.batch_id "
        "FROM practice_results pr JOIN practice_sessions ps ON ps.id = pr.session_id "
        "WHERE ps.status = 'submitted' AND pr.specialty IN ("
        + ", ".join(f":{k}" for k in params) + ")"
    ), params).fetchall()

    batch_ids = {r[3] for r in rows if r[3] is not None}
    batches = {b.id: b for b in db.query(Batch).filter(Batch.id.in_(batch_ids or {0})).all()}
    chart_ids = {r[1] for r in rows}
    charts = {c.id: c for c in db.query(Chart).filter(Chart.id.in_(chart_ids or {0})).all()}
    keys = {k.chart_id: k for k in db.query(AnswerKey).filter(AnswerKey.chart_id.in_(chart_ids or {0})).all()}

    per_batch: dict = {}
    skipped_closed = 0
    for session_id, chart_id, before, batch_id in rows:
        b = batches.get(batch_id)
        closed = bool(b and b.status == BatchStatus.CLOSED)
        if closed and not include_closed:
            skipped_closed += 1
            continue
        chart, key = charts.get(chart_id), keys.get(chart_id)
        if not chart or not key:
            continue
        res = regrade_practice_chart(db, session_id, chart, key, ip_cfg, op_cfg, edsp_cfg)
        if res is None:
            continue
        _tally(per_batch, batch_id, b, closed, before, res.get("weighted_score"))

    return _rescore_report(db, per_batch, include_closed, apply, skipped_closed)


def regrade_all_em(db, include_closed: bool = False, apply: bool = False) -> dict:
    """
    Re-score every submitted E/M and ED Profee result on the current rules —
    the E/M twin of regrade_all_ip, with the same preview/apply and
    closed-batch behaviour, and the same per-batch report.
    """
    from sqlalchemy import text
    from models import Batch, BatchStatus, Specialty

    em_values = sorted(s.value for s in (Specialty.EM, Specialty.ED_PROFEE))
    params = {f"sp{i}": v for i, v in enumerate(em_values)}
    rows = db.execute(text(
        "SELECT pr.session_id, pr.chart_id, pr.total_score, ps.batch_id, pr.specialty "
        "FROM practice_results pr JOIN practice_sessions ps ON ps.id = pr.session_id "
        "WHERE ps.status = 'submitted' AND pr.specialty IN ("
        + ", ".join(f":{k}" for k in params) + ")"
    ), params).fetchall()
    batch_ids = {r[3] for r in rows if r[3] is not None}
    batches = {b.id: b for b in db.query(Batch).filter(Batch.id.in_(batch_ids or {0})).all()}

    per_batch: dict = {}
    skipped_closed = 0
    for session_id, chart_id, before, batch_id, spec in rows:
        b = batches.get(batch_id)
        closed = bool(b and b.status == BatchStatus.CLOSED)
        if closed and not include_closed:
            skipped_closed += 1
            continue
        after = regrade_em_result(db, session_id, chart_id, spec)
        if after is _NOT_GRADED:
            continue
        _tally(per_batch, batch_id, b, closed, before, after)
    return _rescore_report(db, per_batch, include_closed, apply, skipped_closed)


def _tally(per_batch: dict, batch_id, b, closed: bool, before, after) -> None:
    d = per_batch.setdefault(batch_id, {
        "batch_id": batch_id, "batch_name": b.name if b else None, "closed": closed,
        "results": 0, "changed": 0, "now_pending": 0,
        "_before": [], "_after": []})
    d["results"] += 1
    if after != before:
        d["changed"] += 1
    if after is None:
        d["now_pending"] += 1
    if before is not None:
        d["_before"].append(before)
    if after is not None:
        d["_after"].append(after)


def _rescore_report(db, per_batch: dict, include_closed: bool, apply: bool,
                    skipped_closed: int) -> dict:
    """Per-batch summary of a rules re-score; commits only when applying."""
    def _avg(xs):
        return round(sum(xs) / len(xs), 1) if xs else None

    out = []
    for d in per_batch.values():
        d["avg_before"] = _avg(d.pop("_before"))
        d["avg_after"] = _avg(d.pop("_after"))
        out.append(d)
    out.sort(key=lambda d: (d["batch_name"] or ""))

    if apply:
        db.commit()
    else:
        db.rollback()
    return {
        "applied": apply,
        "include_closed": include_closed,
        "results": sum(d["results"] for d in out),
        "changed": sum(d["changed"] for d in out),
        "now_pending": sum(d["now_pending"] for d in out),
        "skipped_closed": skipped_closed,
        "batches": out,
    }
