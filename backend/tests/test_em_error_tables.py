"""
E/M and ED Profee reach the same error tables as IP and OP (user, 2026-12:
"all our reports... should be similar, we shouldn't have deviation").

Every error table — batch PDF, coder PDF, Error Patterns, most-missed codes —
reads grading_feedback. E/M wrote nothing there, so its batch PDF printed no
error tables at all. These go through the real submit and the real insights
endpoint, and anchor on the codes, so they fail if the rows stop being written.
"""
import pytest

from models import GradingFeedback, GradingResult, Specialty
from routers.practicelab_pkg.shared import MASTER_PASSPHRASE
from test_em_scoring_rules import SPECS, _submit


def _rows(db, chart):
    db.expire_all()
    res = db.query(GradingResult).filter(GradingResult.chart_id == chart.id).one()
    return res, {(f.section.value, f.issue_type.value, f.ak_code or "", f.coder_code or "")
                 for f in res.feedback}


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.value)
def test_a_perfect_chart_writes_no_error_rows(client, db, spec):
    chart, _, _ = _submit(client, db, spec, f"EMET0{spec.name[:3]}")
    assert _rows(db, chart)[1] == set()


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.value)
def test_code_errors_are_written_as_ip_and_op_write_them(client, db, spec):
    wrong = "99213" if spec == Specialty.EM else "99283"
    chart, _, _ = _submit(client, db, spec, f"EMET1{spec.name[:3]}", entry_changes={
        "em_code": wrong,
        "em_dx": [{"code": "E11.65"}, {"code": "J45.909"}],     # wrong PDx, extra Dx, I10 missed
        "em_cpt": [{"code": "20610", "modifier": "LT", "pointers": ["1"], "units": 1}],
    })
    key_code = "99214" if spec == Specialty.EM else "99284"
    _, rows = _rows(db, chart)
    assert ("CPT", "Wrong_Code", key_code, wrong) in rows
    assert ("PDx", "Wrong_Code", "E11.9", "E11.65") in rows
    assert ("SDx", "Missed", "I10", "") in rows
    assert ("CPT", "Wrong_Modifier", "20610", "20610") in rows


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.value)
def test_the_batch_insights_carry_em_errors(client, db, spec):
    chart, _, _ = _submit(client, db, spec, f"EMET2{spec.name[:3]}",
                          entry_changes={"em_dx": [{"code": "E11.9"}]})
    res, _ = _rows(db, chart)
    ins = client.get(f"/practicelab/batches/{res.batch_id}/insights").json()
    team = ins["team_errors"]
    assert any(m["code"] == "I10" for m in team["top_missed_codes"])
    assert any(s["section"] == "SDx" for s in team["by_section"])


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.value)
def test_a_rescore_rewrites_the_error_rows(client, db, spec):
    chart, s, _ = _submit(client, db, spec, f"EMET3{spec.name[:3]}",
                          entry_changes={"em_dx": [{"code": "E11.9"}]})
    res, _ = _rows(db, chart)
    db.query(GradingFeedback).filter(GradingFeedback.result_id == res.id).delete()
    db.commit()
    # Results submitted before this change carry no rows; the E/M Re-score
    # (recommended once after deploy) writes them, score changed or not.
    done = client.post("/practicelab/config/scoring/rescore-em", json={
        "include_closed": True, "apply": True,
        "passphrase": MASTER_PASSPHRASE, "updated_by": "T"}).json()
    assert done["applied"] is True
    assert ("SDx", "Missed", "I10", "") in _rows(db, chart)[1]
