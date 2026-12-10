"""
Inpatient (IP-DRG) scoring on one scale (2026-12).

The defect: an unflagged chart stored its codes stretched to 100 with DRG left
out, while a reviewed chart stored codes + DRG. Two scales side by side ranked
a coder whose DRG was judged WRONG (missed CC, confirmed "correct": 90) above
one whose DRG was right (missed a minor secondary: 83).

Each rule below is one test, anchored on the number the rule produces.
"""
from dataclasses import replace

import pytest
from sqlalchemy import text

from conftest import make_chart
from models import AnswerKey, GradingResult, ScoringConfig, Specialty
from services.grading_engine import (
    IPAnswerKey, IPSubmission, IPScoringCfg, grade_ip, finalize_ip,
)
from test_practice_submission_phase3a import _coder_session

KEY = IPAnswerKey(
    pdx_code="J18.9", pdx_poa="Y",
    sdx=[{"code": "I10", "poa": "Y", "ccmcc": "CC"}, {"code": "E78.5", "poa": "Y"}],
    pcs=[{"code": "0DTJ4ZZ"}],
)
NO_PCS = replace(KEY, pcs=[])
SDX = [{"code": "I10", "poa": "Y"}, {"code": "E78.5", "poa": "Y"}]


def _sub(**o):
    base = dict(pdx_code="J18.9", pdx_poa="Y", sdx=list(SDX), pcs=[{"code": "0DTJ4ZZ"}])
    base.update(o)
    return IPSubmission(**base)


def _total(ak, sub, decision="correct", cfg=None):
    cfg = cfg or IPScoringCfg()
    return finalize_ip(grade_ip(ak, sub, cfg), decision, cfg.pass_threshold)["total_score"]


# ── One scale ─────────────────────────────────────────────────────────────────

def test_an_unflagged_chart_earns_the_drg_points():
    # Missed a non-CC secondary: 20 + 10 + 20 + 40. Was stored as 83 (codes
    # stretched to 100) — below a DRG-wrong chart confirmed correct.
    res = grade_ip(KEY, _sub(sdx=[{"code": "I10", "poa": "Y"}]))
    assert res.drg_flag is False
    assert finalize_ip(res, None)["total_score"] == 90


def test_drg_right_never_ranks_below_drg_wrong():
    right = _total(KEY, _sub(sdx=[{"code": "I10", "poa": "Y"}]))           # minor SDx missed
    wrong = _total(KEY, _sub(sdx=[{"code": "E78.5", "poa": "Y"}]), "wrong")  # CC missed, DRG wrong
    assert right > wrong


def test_a_flagged_chart_is_pending_until_decided():
    res = grade_ip(KEY, _sub(pdx_code="J15.9"))
    assert res.drg_flag is True
    pending = finalize_ip(res, None)
    assert pending["total_score"] is None and pending["pass_fail"] is None
    assert pending["drg_pending"] is True
    assert finalize_ip(res, "correct")["total_score"] == 80
    assert finalize_ip(res, "wrong")["total_score"] == 40


def test_section_points_add_up_to_the_total():
    # Three key secondaries, one matched: 6.67 would round to 7 on its own.
    ak = replace(KEY, sdx=SDX + [{"code": "R05.9", "poa": "Y"}])
    fin = finalize_ip(grade_ip(ak, _sub(sdx=[{"code": "E78.5", "poa": "Y"}])), "correct")
    assert fin["pdx_score"] + fin["sdx_score"] + fin["pcs_score"] + fin["drg_score"] == fin["total_score"]


# ── A section the key does not use ────────────────────────────────────────────

def test_a_section_with_no_key_codes_is_redistributed_including_drg():
    res = grade_ip(NO_PCS, _sub(pcs=[]))
    assert res.pcs_applies is False
    assert res.pdx_exact == pytest.approx(25) and res.drg_weight == pytest.approx(50)
    assert finalize_ip(res, None)["total_score"] == 100


def test_no_pcs_on_the_key_still_scores_a_missed_secondary_out_of_100():
    # PDx 25 + SDx 12.5 + DRG 50 = 87.5 -> 88. Was 83, with PCS's 20 free.
    assert _total(NO_PCS, _sub(pcs=[], sdx=[{"code": "I10", "poa": "Y"}])) == 88


# ── Extra codes ──────────────────────────────────────────────────────────────

def test_an_extra_code_costs_a_point_not_the_section():
    # Key has one PCS, coder adds a second: 20 + 20 + (20 - 1) + 40.
    res = grade_ip(KEY, _sub(pcs=[{"code": "0DTJ4ZZ"}, {"code": "0DTJ0ZZ"}]))
    assert finalize_ip(res, "correct")["total_score"] == 99


def test_extras_are_capped_per_section():
    five = SDX + [{"code": "R05.9", "poa": "Y"}, {"code": "R50.9", "poa": "Y"},
                  {"code": "R53.83", "poa": "Y"}]
    res = grade_ip(KEY, _sub(sdx=five))
    assert res.sdx_extra == 3 and res.sdx_deduction == 2
    assert finalize_ip(res, None)["total_score"] == 98


def test_an_extra_in_a_section_the_key_does_not_use_costs_a_point():
    # The user's example: no PCS on the key, coder assigns one -> 99.
    res = grade_ip(NO_PCS, _sub(pcs=[{"code": "0DTJ4ZZ"}]))
    assert res.pcs_deduction == 1
    assert finalize_ip(res, "correct")["total_score"] == 99


@pytest.mark.parametrize("cfg", [IPScoringCfg(extra_code_points=0),
                                 IPScoringCfg(extra_code_cap=0),
                                 IPScoringCfg(overcoding_penalty=False)],
                         ids=["zero points", "zero cap", "penalty off"])
def test_extra_codes_can_cost_nothing(cfg):
    res = grade_ip(KEY, _sub(sdx=SDX + [{"code": "R05.9", "poa": "Y"}]), cfg)
    assert finalize_ip(res, None)["total_score"] == 100


def test_the_deduction_follows_the_settings():
    cfg = IPScoringCfg(extra_code_points=2, extra_code_cap=5)
    four = SDX + [{"code": c, "poa": "Y"} for c in ("R05.9", "R50.9", "R53.83", "R51.9")]
    res = grade_ip(KEY, _sub(sdx=four), cfg)
    assert res.sdx_deduction == 5                      # 4 x 2 = 8, capped at 5
    assert finalize_ip(res, None, cfg.pass_threshold)["total_score"] == 95


# ── DRG triggers ─────────────────────────────────────────────────────────────

def test_a_pdx_poa_only_difference_does_not_flag_the_drg():
    res = grade_ip(KEY, _sub(pdx_poa="N"))
    assert res.drg_flag is False
    assert finalize_ip(res, None)["total_score"] == 94      # 30% of PDx's 20 lost (CR-021-Dec)


# ── Through the app ──────────────────────────────────────────────────────────

APP_KEY = {"pdx_code": "J18.9", "pdx_poa": "Y",
           "sdx": [{"code": "I10", "poa": "Y", "ccmcc": "CC"}, {"code": "E78.5", "poa": "Y"}],
           "pcs": [{"code": "0DTJ4ZZ"}]}


def _entry(cid, **o):
    e = {"chart_id": cid, "pdx_code": "J18.9", "pdx_poa": "Y", "sdx": list(SDX),
         "pcs": [{"code": "0DTJ4ZZ"}], "cpt": [], "flagged": False, "coder_notes": ""}
    e.update(o)
    return e


def _setup(client, db, tag, **entry_kw):
    chart = make_chart(db, specialty=Specialty.IP_DRG.value, chart_number=f"IPS{tag}")
    db.add(AnswerKey(chart_id=chart.id, specialty=Specialty.IP_DRG, entered_by="QA", **APP_KEY))
    db.commit()
    s = _coder_session(client, Specialty.IP_DRG, chart.id)
    r = client.post(f"/practicelab/practice-sessions/{s['session_id']}/submit",
                    json={"entries": [_entry(chart.id, **entry_kw)]})
    assert r.status_code == 200, r.text
    return chart, s


def _stored(db, s, chart):
    db.expire_all()
    pr = db.execute(text("SELECT total_score FROM practice_results WHERE session_id=:s"),
                    {"s": s["session_id"]}).scalar()
    gr = db.query(GradingResult).filter_by(batch_id=s["batch_id"], chart_id=chart.id).one()
    return pr, gr


def test_a_pending_chart_is_stored_without_a_score(client, db):
    chart, s = _setup(client, db, "P1", pdx_code="J15.9")
    pr, gr = _stored(db, s, chart)
    assert pr is None and gr.total_score is None and gr.pass_fail is None
    assert gr.drg_flag is True and gr.drg_score is None


def test_both_review_screens_agree_and_a_repeat_does_not_compound(client, db):
    chart, s = _setup(client, db, "P2", pdx_code="J15.9")
    url = f"/practicelab/practice-sessions/{s['session_id']}/chart/{chart.id}/drg-review"
    for _ in range(3):
        assert client.post(url, json={"drg_error": False, "reviewed_by": "T"}).status_code == 200
    pr, gr = _stored(db, s, chart)
    assert pr == gr.total_score == 80

    # The DRG Review tab, changing the decision: allowed, same arithmetic.
    r = client.post(f"/practicelab/results/{gr.id}/drg-decision",
                    json={"drg_error": True, "reviewer": "T"})
    assert r.status_code == 200, r.text
    pr, gr = _stored(db, s, chart)
    assert pr == gr.total_score == 40 and gr.drg_override == "Y"


def test_a_decision_is_logged_including_a_change(client, db):
    chart, s = _setup(client, db, "P3", pdx_code="J15.9")
    url = f"/practicelab/practice-sessions/{s['session_id']}/chart/{chart.id}/drg-review"
    client.post(url, json={"drg_error": False, "reviewed_by": "Asha"})
    client.post(url, json={"drg_error": True, "reviewed_by": "Asha"})
    rows = db.execute(text("SELECT details FROM session_events WHERE batch_id=:b AND action='drg_decision' "
                           "ORDER BY id"), {"b": s["batch_id"]}).fetchall()
    assert [r[0].split(": ", 1)[1] for r in rows] == ["DRG correct", "DRG changed from correct to wrong"]


def test_a_key_edit_regrades_and_keeps_the_drg_decision(client, db):
    from routers.practicelab_pkg.chart_grading import regrade_chart_everywhere
    from services.grading_engine import DEFAULT_IP_CFG, DEFAULT_OP_CFG
    chart, s = _setup(client, db, "P4", pdx_code="J15.9")
    client.post(f"/practicelab/practice-sessions/{s['session_id']}/chart/{chart.id}/drg-review",
                json={"drg_error": False, "reviewed_by": "T"})
    # Raised AttributeError (no query_flag on the re-grade entry) before.
    out = regrade_chart_everywhere(db, chart.id, DEFAULT_IP_CFG, DEFAULT_OP_CFG)
    assert out["regraded"] == 1
    pr, gr = _stored(db, s, chart)
    assert pr == gr.total_score == 80 and gr.drg_reviewed and gr.drg_override == "N"


def test_drg_accuracy_counts_unflagged_charts_as_correct(client, db):
    chart, s = _setup(client, db, "P5")                       # all right, unflagged
    res = client.get(f"/practicelab/batches/{s['batch_id']}/results").json()
    dpo = res["coder_summaries"][0]["cumulative_dpo"]
    assert dpo["drg_correct"] == 1 and dpo["drg_total"] == 1


def test_extra_code_settings_save_and_apply(client, db):
    from routers.practicelab_pkg.shared import MASTER_PASSPHRASE
    body = {"specialty_type": "IP", "pdx_weight": 20, "sdx_weight": 20, "pcs_weight": 20,
            "drg_weight": 40, "pass_threshold": 80, "drg_triggers": ["pdx_mismatch"],
            "overcoding_penalty": True, "extra_code_points": 0, "extra_code_cap": 2,
            "passphrase": MASTER_PASSPHRASE, "updated_by": "T"}
    assert client.put("/practicelab/config/scoring", json=body).status_code == 200
    got = client.get("/practicelab/config/scoring").json()["IP"]
    assert got["extra_code_points"] == 0 and got["extra_code_cap"] == 2
    chart, s = _setup(client, db, "P6", pcs=[{"code": "0DTJ4ZZ"}, {"code": "0DTJ0ZZ"}])
    pr, gr = _stored(db, s, chart)
    assert pr == 100                                    # extra PCS, no deduction
    body.update(extra_code_points=-1)
    assert client.put("/practicelab/config/scoring", json=body).status_code == 400
    db.query(ScoringConfig).filter_by(specialty_type="IP").delete()
    db.commit()


def test_rescore_previews_without_writing_and_spares_closed_batches(client, db):
    from routers.practicelab_pkg.shared import MASTER_PASSPHRASE
    from models import Batch, BatchStatus
    chart, s = _setup(client, db, "P7", sdx=[{"code": "I10", "poa": "Y"}])
    # Make the stored score look like the old scale (codes stretched to 100).
    db.execute(text("UPDATE practice_results SET total_score=83 WHERE session_id=:s"), {"s": s["session_id"]})
    db.commit()
    prev = client.post("/practicelab/config/scoring/rescore-ip", json={"apply": False}).json()
    assert prev["changed"] >= 1 and prev["applied"] is False
    assert _stored(db, s, chart)[0] == 83                       # preview wrote nothing

    db.query(Batch).filter_by(id=s["batch_id"]).update({"status": BatchStatus.CLOSED})
    db.commit()
    r = client.post("/practicelab/config/scoring/rescore-ip",
                    json={"apply": True, "passphrase": MASTER_PASSPHRASE}).json()
    assert r["skipped_closed"] >= 1 and _stored(db, s, chart)[0] == 83

    assert client.post("/practicelab/config/scoring/rescore-ip",
                       json={"apply": True, "include_closed": True, "passphrase": "nope"}).status_code == 403
    client.post("/practicelab/config/scoring/rescore-ip",
                json={"apply": True, "include_closed": True, "passphrase": MASTER_PASSPHRASE})
    assert _stored(db, s, chart)[0] == 90
