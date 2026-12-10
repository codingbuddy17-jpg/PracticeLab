"""
CR-021-Dec: one partial-credit rule in every specialty, and the OP family and
ED Single Path scored on the inpatient rules.

* A right code with one wrong detail — POA, modifier, Dx pointers, units —
  keeps PARTIAL_CREDIT (70%) of that code's points, once per line.
* OP / ED Single Path: an unused section's weight goes to the others, an extra
  code costs the IP setting's points (capped per section), totals round
  half-up, and an ED Single Path level the key leaves blank drops out.
"""
from dataclasses import replace

from services.grading_engine import (
    DEFAULT_EDSP_CFG, DEFAULT_IP_CFG, DEFAULT_OP_CFG, PARTIAL_CREDIT,
    EDSinglePathAnswerKey, EDSinglePathSubmission, IPAnswerKey, IPSubmission,
    OPAnswerKey, OPSubmission, _match_cpt, finalize_ip, grade_ed_single_path,
    grade_ip, grade_op,
)

CPT = [{"code": "25600", "modifier": "RT"}]


def _op(sdx_k, cpt_k, sdx_c, cpt_c, cfg=DEFAULT_OP_CFG, ptr=False, pdx_c="S52.501A"):
    return grade_op(OPAnswerKey(pdx_code="S52.501A", sdx=sdx_k, cpt=cpt_k),
                    OPSubmission(pdx_code=pdx_c, sdx=sdx_c, cpt=cpt_c),
                    cfg, check_pointers=ptr)


def test_partial_credit_is_seventy_percent():
    assert PARTIAL_CREDIT == 0.7


# ── 70%: CPT line details ────────────────────────────────────────────────────

def test_wrong_modifier_keeps_partial_credit():
    m, _, fb = _match_cpt(CPT, [{"code": "25600", "modifier": "LT"}], True)
    assert m == PARTIAL_CREDIT
    assert [f.issue_type for f in fb] == ["Wrong_Modifier"]


def test_wrong_units_keeps_partial_credit():
    key = [{"code": "25600", "modifier": "RT", "units": "2"}]
    m, _, fb = _match_cpt(key, [{"code": "25600", "modifier": "RT", "units": "1"}], True)
    assert m == PARTIAL_CREDIT
    assert [f.issue_type for f in fb] == ["Wrong_Units"]


def test_wrong_pointers_keep_partial_credit():
    key = [{"code": "25600", "modifier": "RT", "pointers": ["1"]}]
    m, _, fb = _match_cpt(key, [{"code": "25600", "modifier": "RT", "pointers": ["2"]}], True,
                          ak_dx=["S52.501A", "W19.XXXA"], cdr_dx=["S52.501A", "W19.XXXA"],
                          check_pointers=True)
    assert m == PARTIAL_CREDIT
    assert [f.issue_type for f in fb] == ["Wrong_Pointer"]


def test_details_never_stack():
    key = [{"code": "25600", "modifier": "RT", "units": "2"}]
    m, _, fb = _match_cpt(key, [{"code": "25600", "modifier": "LT", "units": "1"}], True)
    assert m == PARTIAL_CREDIT
    assert sorted(f.issue_type for f in fb) == ["Wrong_Modifier", "Wrong_Units"]


def test_exact_modifier_pairs_first():
    # Two lines of one code: the exact pair must not be spent on the wrong one.
    key = [{"code": "11042", "modifier": "59"}, {"code": "11042", "modifier": ""}]
    m, _, fb = _match_cpt(key, [{"code": "11042", "modifier": ""},
                                {"code": "11042", "modifier": "59"}], True)
    assert m == 2.0 and not fb


def test_op_wrong_modifier_scores_seventy_percent_of_cpt():
    r = _op([], CPT, [], [{"code": "25600", "modifier": "LT"}])
    full = _op([], CPT, [], CPT)
    assert full.total_score == 100
    # CPT is 50 of 75 before redistribution -> 66.67; 30% of it is 20.
    assert r.total_score == 80


# ── 70%: POA on inpatient ────────────────────────────────────────────────────

def _ip(pdx_poa, sdx):
    ak = IPAnswerKey(pdx_code="J18.9", pdx_poa="Y",
                     sdx=[{"code": "I10", "poa": "Y"}, {"code": "E11.9", "poa": "Y"}], pcs=[])
    return finalize_ip(grade_ip(ak, IPSubmission(pdx_code="J18.9", pdx_poa=pdx_poa, sdx=sdx, pcs=[])),
                       "correct")


GOOD_SDX = [{"code": "I10", "poa": "Y"}, {"code": "E11.9", "poa": "Y"}]


def test_ip_pdx_wrong_poa_keeps_partial_credit():
    assert _ip("Y", GOOD_SDX)["total_score"] == 100
    # PDx is 25 on this chart (no PCS): 30% of it is 7.5 -> 92.5 -> 93.
    assert _ip("N", GOOD_SDX)["total_score"] == 93


def test_ip_sdx_wrong_poa_keeps_partial_credit():
    r = _ip("Y", [{"code": "I10", "poa": "N"}, {"code": "E11.9", "poa": "Y"}])
    # One of two SDx at 70%: 25 * 0.85 = 21.25.
    assert r["sdx_score"] == 21 and r["total_score"] == 96


def test_ip_pdx_wrong_poa_does_not_flag_drg():
    ak = IPAnswerKey(pdx_code="J18.9", pdx_poa="Y", sdx=[], pcs=[])
    res = grade_ip(ak, IPSubmission(pdx_code="J18.9", pdx_poa="N", sdx=[], pcs=[]))
    assert not res.drg_flag


# ── OP family on the IP rules ────────────────────────────────────────────────

def test_op_unused_section_redistributes():
    r = _op([], CPT, [], CPT)
    assert (r.pdx_score, r.sdx_score, r.cpt_score, r.total_score) == (33, 0, 67, 100)


def test_op_extra_code_costs_ip_setting_not_section():
    # Before: one extra SDx on a key with none cost all 25 points.
    r = _op([], CPT, [{"code": "R51.9"}], CPT)
    assert r.total_score == 99
    r = _op([{"code": "I10"}], CPT, [{"code": "I10"}, {"code": "E78.5"}], CPT)
    assert r.total_score == 99


def test_op_extra_codes_capped_per_section():
    extras = [{"code": c} for c in ("R51.9", "R50.9", "R11.0", "R10.9")]
    assert _op([], CPT, extras, CPT).total_score == 98


def test_op_extra_code_follows_configured_points():
    cfg = replace(DEFAULT_OP_CFG, extra_code_points=0.0)
    assert _op([], CPT, [{"code": "R51.9"}], CPT, cfg).total_score == 100
    cfg = replace(DEFAULT_OP_CFG, extra_code_points=3.0, extra_code_cap=5.0)
    assert _op([], CPT, [{"code": "R51.9"}], CPT, cfg).total_score == 97


def test_op_penalty_off_costs_nothing():
    cfg = replace(DEFAULT_OP_CFG, overcoding_penalty=False)
    assert _op([], CPT, [{"code": "R51.9"}], CPT, cfg).total_score == 100


def test_op_total_never_negative():
    extras = [{"code": "R51.9"}, {"code": "R50.9"}]
    r = _op([], CPT, extras, [], pdx_c="Z00.00")
    assert r.total_score == 0


def test_op_sections_add_up_to_total():
    r = _op([{"code": "I10"}, {"code": "E11.9"}, {"code": "E78.5"}], CPT,
            [{"code": "I10"}], CPT)
    assert r.pdx_score + r.sdx_score + r.cpt_score == r.total_score


def test_op_half_up_rounding():
    # PDx wrong, 1 of 2 SDx on a 37/13/50 chart: 6.5 + 50 = 56.5 -> 57.
    # round() is banker's and gave 56.
    cfg = replace(DEFAULT_OP_CFG, pdx_weight=37, sdx_weight=13, cpt_weight=50)
    r = _op([{"code": "I10"}, {"code": "E11.9"}], CPT, [{"code": "I10"}], CPT, cfg, pdx_c="Z00.00")
    assert r.total_score == 57


def test_ancillary_dx_only_scores_on_diagnoses():
    cfg = replace(DEFAULT_OP_CFG, pdx_weight=50, sdx_weight=50, cpt_weight=0)
    r = _op([], [], [], [], cfg)
    assert r.total_score == 100 and r.cpt_score == 0
    # CPT is not graded at all when it carries no weight.
    r = _op([], [], [], CPT, cfg)
    assert r.total_score == 100


# ── ED Single Path ───────────────────────────────────────────────────────────

def _edsp(fac_k, pro_k, fac_c, pro_c, cpt_k=(), cpt_c=(), sdx_c=()):
    ak = EDSinglePathAnswerKey(pdx_code="S52.501A", sdx=[], cpt=list(cpt_k),
                               facility_level=fac_k, profee_level=pro_k)
    s = EDSinglePathSubmission(pdx_code="S52.501A", sdx=list(sdx_c), cpt=list(cpt_c),
                               facility_level=fac_c, profee_level=pro_c)
    return grade_ed_single_path(ak, s, DEFAULT_EDSP_CFG)


def test_edsp_blank_level_drops_out():
    # Before: 80 for a perfect chart whose key left the profee level blank.
    r = _edsp("99284", "", "99284", "")
    assert r.total_score == 100 and r.profee_level_score == 0


def test_edsp_blank_level_coded_costs_nothing():
    assert _edsp("99284", "", "99284", "99284").total_score == 100


def test_edsp_wrong_level_costs_its_share():
    r = _edsp("99284", "99284", "99284", "99283", CPT, CPT)
    assert r.total_score == 75 and not r.profee_level_ok


def test_edsp_extra_code_costs_ip_setting():
    r = _edsp("99284", "99284", "99284", "99284", CPT, CPT, sdx_c=[{"code": "R51.9"}])
    assert r.total_score == 99


def test_edsp_wrong_modifier_keeps_partial_credit():
    r = _edsp("99284", "99284", "99284", "99284", CPT, [{"code": "25600", "modifier": "LT"}])
    # CPT is 25 of 100 here: 30% of it is 7.5 -> 92.5 -> 93.
    assert r.total_score == 93


# ── Chart grading takes the extra-code setting from the IP config ────────────

def test_chart_grading_uses_ip_extra_code_setting():
    from types import SimpleNamespace
    from models import Specialty
    from routers.practicelab_pkg.chart_grading import _grade_chart_for_sp
    chart = SimpleNamespace(specialty=Specialty.ED_FACILITY)
    key = SimpleNamespace(pdx_code="S52.501A", sdx=[], cpt=CPT, pcs=[], pdx_poa="")
    sub = {"pdx_code": "S52.501A", "sdx": [{"code": "R51.9"}], "cpt": CPT}
    res, _ = _grade_chart_for_sp(chart, key, sub, DEFAULT_IP_CFG, DEFAULT_OP_CFG, DEFAULT_EDSP_CFG)
    assert res["weighted_score"] == 99
    ip = replace(DEFAULT_IP_CFG, extra_code_points=0.0)
    res, _ = _grade_chart_for_sp(chart, key, sub, ip, DEFAULT_OP_CFG, DEFAULT_EDSP_CFG)
    assert res["weighted_score"] == 100


def test_em_pointer_and_units_credit_is_partial_credit():
    import inspect
    from routers.practicelab_pkg import em_grading
    src = inspect.getsource(em_grading)
    assert em_grading.MODIFIER_CREDIT == PARTIAL_CREDIT
    assert "min(credit, 0.5)" not in src


# ── Through the app: Re-score and the Excel headings ─────────────────────────

def _op_setup(client, db, spec, tag, key, entry):
    from conftest import make_chart
    from models import AnswerKey
    from test_practice_submission_phase3a import _coder_session
    chart = make_chart(db, specialty=spec.value, chart_number=f"CR21{tag}")
    db.add(AnswerKey(chart_id=chart.id, specialty=spec, entered_by="QA", **key))
    db.commit()
    s = _coder_session(client, spec, chart.id)
    body = {"chart_id": chart.id, "pdx_code": "", "pdx_poa": "", "sdx": [], "pcs": [],
            "cpt": [], "flagged": False, "coder_notes": ""}
    body.update(entry)
    r = client.post(f"/practicelab/practice-sessions/{s['session_id']}/submit",
                    json={"entries": [body]})
    assert r.status_code == 200, r.text
    return chart, s


def _stored_total(db, s):
    from sqlalchemy import text
    db.expire_all()
    return db.execute(text("SELECT total_score FROM practice_results WHERE session_id=:s"),
                      {"s": s["session_id"]}).scalar()


def test_rescore_op_previews_then_applies(client, db):
    from sqlalchemy import text
    from models import Specialty
    from routers.practicelab_pkg.shared import MASTER_PASSPHRASE
    chart, s = _op_setup(client, db, Specialty.ED_FACILITY, "A",
                         {"pdx_code": "S52.501A", "sdx": [], "cpt": CPT},
                         {"pdx_code": "S52.501A", "sdx": [{"code": "R51.9"}], "cpt": CPT})
    assert _stored_total(db, s) == 99
    # Stored under the old rules: an extra SDx on a key with none cost 25.
    db.execute(text("UPDATE practice_results SET total_score=75 WHERE session_id=:s"),
               {"s": s["session_id"]})
    db.commit()
    prev = client.post("/practicelab/config/scoring/rescore-op", json={"apply": False}).json()
    assert prev["applied"] is False and prev["changed"] >= 1
    assert _stored_total(db, s) == 75
    assert client.post("/practicelab/config/scoring/rescore-op",
                       json={"apply": True, "passphrase": "nope"}).status_code == 403
    done = client.post("/practicelab/config/scoring/rescore-op",
                       json={"apply": True, "passphrase": MASTER_PASSPHRASE,
                             "updated_by": "T"}).json()
    assert done["applied"] is True and _stored_total(db, s) == 99


def test_rescore_op_leaves_inpatient_alone(client, db):
    from routers.practicelab_pkg.chart_grading import OP_RESCORE_VALUES
    assert "IP-DRG" not in OP_RESCORE_VALUES and "E/M" not in OP_RESCORE_VALUES
    assert "ED Profee" not in OP_RESCORE_VALUES


def test_excel_heads_use_the_specialtys_own_weights(client, db):
    import io
    from openpyxl import load_workbook
    from models import Specialty
    chart, s = _op_setup(client, db, Specialty.ED_SINGLE_PATH, "B",
                         {"pdx_code": "S52.501A", "sdx": [], "cpt": [],
                          "facility_level": "99284", "profee_level": ""},
                         {"pdx_code": "S52.501A", "facility_level": "99284"})
    assert _stored_total(db, s) == 100
    r = client.get(f"/practicelab/batches/{s['batch_id']}/results/export")
    assert r.status_code == 200
    ws = load_workbook(io.BytesIO(r.content))["Results by Chart"]
    heads = [c.value for row in ws.iter_rows(max_row=6) for c in row if c.value]
    assert "PDx points (of 20)" in heads and "ED levels points (of 40)" in heads
    assert "Facility level" in heads and "Professional level" in heads
    vals = [c.value for row in ws.iter_rows() for c in row]
    assert "Right" in vals and "Not in key" in vals
