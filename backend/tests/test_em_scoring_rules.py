"""
E/M and ED Profee scoring rules (user, 2026-12), held through the real submit
path in both specialties:

* the E/M code must match the key exactly — 99284 or 99204 for a 99214 key
  used to score full marks because they share the complexity word;
* a right code with the wrong modifier keeps 70% of its points, on the E/M
  line and on a CPT line alike;
* an extra Dx or CPT code costs the INPATIENT extra-code points, capped per
  part, and still costs them when the key has none in that part;
* stored results move onto the rules through the E/M re-score.
"""
import json

import pytest
from sqlalchemy import text

from conftest import make_chart
from models import Batch, BatchStatus, ScoringConfig, Specialty
from routers.practicelab_pkg.shared import MASTER_PASSPHRASE
from test_practice_submission_phase3a import _coder_session, _em_entry, _em_key_payload

SPECS = [Specialty.EM, Specialty.ED_PROFEE]


def _submit(client, db, spec, number, key_changes=None, entry_changes=None):
    chart = make_chart(db, specialty=spec.value, chart_number=number)
    db.commit()
    key = {**_em_key_payload(chart.id, spec), **(key_changes or {})}
    assert client.post("/practicelab/em/answer-key", json=key).status_code == 200
    session = _coder_session(client, spec, chart.id)
    entry = _em_entry(chart.id, spec)
    entry["em_data"].update(entry_changes or {})
    r = client.post(f"/practicelab/practice-sessions/{session['session_id']}/submit",
                    json={"entries": [entry]})
    assert r.status_code == 200, r.text
    return chart, session, r.json()["results"][0]


def _total(db, session, chart):
    db.expire_all()
    return db.execute(text(
        "SELECT total_score FROM practice_results WHERE session_id=:s AND chart_id=:c"),
        {"s": session["session_id"], "c": chart.id}).scalar()


def _issues(result):
    return [str(f.get("issue") or "") for f in result.get("feedback") or []]


@pytest.mark.parametrize("spec,wrong", [
    (Specialty.EM, "99284"),         # ED code on an office visit
    (Specialty.EM, "99204"),         # new patient for established, same "Moderate"
    (Specialty.ED_PROFEE, "99214"),  # office code on an ED chart
    (Specialty.ED_PROFEE, "99204"),
], ids=lambda v: getattr(v, "value", v))
def test_a_code_from_another_ladder_earns_no_level_points(client, db, spec, wrong):
    chart, s, res = _submit(client, db, spec, f"EMR{spec.name[:3]}{wrong}",
                            entry_changes={"em_code": wrong})
    assert _total(db, s, chart) < 100
    assert any(i.startswith("E/M Level: 0.0/") for i in _issues(res))


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.value)
def test_the_exact_code_still_scores_full(client, db, spec):
    chart, s, _ = _submit(client, db, spec, f"EMRFULL{spec.name[:3]}")
    assert _total(db, s, chart) == 100


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.value)
def test_a_wrong_em_modifier_keeps_70_percent_of_the_level(client, db, spec):
    chart, s, res = _submit(client, db, spec, f"EMRMOD{spec.name[:3]}",
                            key_changes={"em_modifier": "25"})
    level = next(i for i in _issues(res) if i.startswith("E/M Level:"))
    earned, out_of = [float(x) for x in level.split(":")[1].split("pts")[0].split("/")]
    assert earned == pytest.approx(out_of * 0.7, abs=0.06)
    assert any("30% of the E/M level points lost" in i for i in _issues(res))


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.value)
def test_a_wrong_cpt_modifier_keeps_70_percent_of_the_line(client, db, spec):
    rows = [{"code": "20610", "modifier": "LT", "pointers": ["1"], "units": 1}]
    chart, s, res = _submit(client, db, spec, f"EMRCPT{spec.name[:3]}",
                            entry_changes={"em_cpt": rows})
    cpt = next(i for i in _issues(res) if i.startswith("CPT:"))
    earned, out_of = [float(x) for x in cpt.split(":")[1].split("pts")[0].split("/")]
    assert earned == pytest.approx(out_of * 0.7, abs=0.06)
    assert any(i.startswith("Modifier on CPT 20610") for i in _issues(res))


def _ip_extra(db, points, cap):
    row = db.query(ScoringConfig).filter_by(specialty_type="IP").first()
    if row is None:
        row = ScoringConfig(specialty_type="IP", pdx_weight=20, sdx_weight=20, pcs_weight=20,
                            drg_weight=40, pass_threshold=80, overcoding_penalty=True)
        db.add(row)
    row.extra_code_points, row.extra_code_cap = points, cap
    db.commit()


@pytest.mark.parametrize("points,cap,expected", [(1, 2, 98), (0, 2, 100), (3, 5, 95)])
def test_extra_diagnoses_follow_the_inpatient_setting(client, db, points, cap, expected):
    _ip_extra(db, points, cap)
    try:
        extra = [{"code": "E11.9"}, {"code": "I10"}, {"code": "E78.5"},
                 {"code": "K21.9"}, {"code": "Z79.4"}]       # three beyond the key's two
        chart, s, res = _submit(client, db, Specialty.EM, f"EMRX{points}{cap}",
                                entry_changes={"em_dx": extra})
        assert _total(db, s, chart) == expected
        assert any("3 extra Dx codes beyond the key" in i for i in _issues(res))
    finally:
        db.query(ScoringConfig).filter_by(specialty_type="IP").delete()
        db.commit()


def test_extra_cpt_costs_points_when_the_key_has_none(client, db):
    chart, s, res = _submit(
        client, db, Specialty.ED_PROFEE, "EMRNOCPT",
        key_changes={"procedure_cpts": []},
        entry_changes={"em_cpt": [{"code": "93000", "modifier": "", "units": 1},
                                  {"code": "36415", "modifier": "", "units": 1}]})
    assert _total(db, s, chart) == 98
    assert any(i.startswith("CPT: -2.0 pts (none expected)") for i in _issues(res))
    review = client.get(f"/practicelab/practice-sessions/{s['session_id']}/review").json()
    cpt = next(sec for c in review["charts"] for sec in c["review"]["sections"]
               if sec["key"] == "cpt")
    assert cpt["points"] == -2.0


def test_rescore_moves_stored_results_onto_the_rules(client, db):
    chart, s, _ = _submit(client, db, Specialty.EM, "EMRRESCORE",
                          entry_changes={"em_code": "99284"})
    now = _total(db, s, chart)
    # A result stored under the old rule, which passed the wrong ladder.
    db.execute(text("UPDATE practice_results SET total_score=100 WHERE session_id=:s"),
               {"s": s["session_id"]})
    db.commit()

    preview = client.post("/practicelab/config/scoring/rescore-em",
                          json={"include_closed": False, "apply": False}).json()
    assert preview["applied"] is False and preview["changed"] >= 1
    assert _total(db, s, chart) == 100                    # preview wrote nothing

    refused = client.post("/practicelab/config/scoring/rescore-em",
                          json={"include_closed": False, "apply": True, "passphrase": "no"})
    assert refused.status_code == 403

    db.query(Batch).filter(Batch.id == s["batch_id"]).update({"status": BatchStatus.CLOSED})
    db.commit()
    held = client.post("/practicelab/config/scoring/rescore-em",
                       json={"include_closed": False, "apply": True,
                             "passphrase": MASTER_PASSPHRASE, "updated_by": "T"}).json()
    assert held["skipped_closed"] >= 1 and _total(db, s, chart) == 100

    done = client.post("/practicelab/config/scoring/rescore-em",
                       json={"include_closed": True, "apply": True,
                             "passphrase": MASTER_PASSPHRASE, "updated_by": "T"}).json()
    assert done["applied"] is True and _total(db, s, chart) == now
    logged = db.execute(text(
        "SELECT details FROM session_events WHERE batch_id=:b AND action='rescore'"),
        {"b": s["batch_id"]}).scalars().all()
    assert logged and "E/M rules" in logged[0]


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.value)
def test_the_total_is_a_whole_number_and_a_rescore_settles(client, db, spec):
    """
    practice_results.total_score is INTEGER. PostgreSQL rounded a fractional
    E/M total on write, while PASS/FAIL was decided on the fraction and the
    re-score compared stored with unrounded, so it reported the same results
    as changed on every run, even straight after an Apply.
    """
    # One of two diagnoses missed: the grader's raw total is 88.3.
    chart, s, res = _submit(client, db, spec, f"EMRINT{spec.name[:3]}",
                            entry_changes={"em_dx": [{"code": "E11.9"}]})
    assert res["total_score"] == 88
    assert _total(db, s, chart) == 88
    preview = client.post("/practicelab/config/scoring/rescore-em",
                          json={"include_closed": True, "apply": False}).json()
    mine = next(b for b in preview["batches"] if b["batch_id"] == s["batch_id"])
    assert mine["changed"] == 0
