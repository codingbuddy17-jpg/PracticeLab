"""
Editing an E/M key re-grades the work already scored on it (CR-013-Dec).

Before this, the chart-wide re-grade returned early for E/M, so an edited key
left every result graded on the old key while later submits were graded on
the new one: one chart, two truths, nothing on screen saying so. The edit is
now held to the IP/OP rules — passphrase to change an existing key, and closed
batches rewritten only when the trainer says so.
"""
import pytest
from sqlalchemy import text

from conftest import make_chart
from models import Batch, BatchStatus, GradingResult, Specialty
from test_practice_submission_phase3a import _coder_session, _em_entry, _em_key_payload

PASS = "test-passphrase"


def _scored(client, db, spec, number):
    chart = make_chart(db, specialty=spec.value, chart_number=number)
    db.commit()
    assert client.post("/practicelab/em/answer-key",
                       json=_em_key_payload(chart.id, spec)).status_code == 200
    session = _coder_session(client, spec, chart.id)
    r = client.post(f"/practicelab/practice-sessions/{session['session_id']}/submit",
                    json={"entries": [_em_entry(chart.id, spec)]})
    assert r.status_code == 200 and r.json()["results"][0]["total_score"] == 100
    return chart, session


def _score(db, session, chart):
    db.expire_all()
    stored = db.execute(text(
        "SELECT total_score FROM practice_results WHERE session_id=:s AND chart_id=:c"),
        {"s": session["session_id"], "c": chart.id}).scalar()
    mirrored = db.query(GradingResult).filter_by(
        batch_id=session["batch_id"], chart_id=chart.id).one().total_score
    assert stored == mirrored, "practice_results and grading_results disagree"
    return stored


def _edit(client, chart, spec, **extra):
    changed = {**_em_key_payload(chart.id, spec), "dx_codes": ["E11.9", "I10", "E78.5"]}
    return client.post("/practicelab/em/answer-key", json={**changed, **extra})


@pytest.mark.parametrize("spec", [Specialty.EM, Specialty.ED_PROFEE], ids=lambda s: s.value)
def test_editing_the_key_regrades_what_was_already_scored(client, db, spec):
    chart, session = _scored(client, db, spec, f"EMRG{spec.name}")

    impact = client.get(f"/practicelab/answer-key/{chart.id}/impact").json()
    assert impact["total_results"] == 1 and impact["closed_batches"] == 0

    r = _edit(client, chart, spec, passphrase=PASS)
    assert r.status_code == 200, r.text
    assert r.json()["regraded"] == 1 and r.json()["created"] is False
    after = _score(db, session, chart)
    assert after < 100                       # the coder lacks the diagnosis the key now has

    # Same answer as re-grading that one session by hand: the two paths agree.
    one = client.post(f"/practicelab/practice-sessions/{session['session_id']}/regrade")
    assert one.status_code == 200, one.text
    assert _score(db, session, chart) == after


def test_changing_an_existing_key_needs_the_passphrase(client, db):
    chart, session = _scored(client, db, Specialty.EM, "EMRGPASS")
    for extra in ({}, {"passphrase": "wrong"}):
        assert _edit(client, chart, Specialty.EM, **extra).status_code == 403
    dx = db.execute(text("SELECT dx_codes FROM em_answer_keys WHERE chart_id=:c"),
                    {"c": chart.id}).scalar()
    assert "E78.5" not in dx                 # refused edits wrote nothing
    assert _score(db, session, chart) == 100


def test_a_closed_batch_is_rewritten_only_when_asked(client, db):
    chart, session = _scored(client, db, Specialty.EM, "EMRGCLOSED")
    db.query(Batch).filter(Batch.id == session["batch_id"]).update(
        {"status": BatchStatus.CLOSED})
    db.commit()

    held = _edit(client, chart, Specialty.EM, passphrase=PASS)
    assert held.status_code == 409 and "closed batch" in held.json()["detail"]
    assert _score(db, session, chart) == 100

    r = _edit(client, chart, Specialty.EM, passphrase=PASS, regrade_closed=True)
    assert r.status_code == 200 and r.json()["regraded"] == 1
    assert _score(db, session, chart) < 100


def test_creating_a_first_key_still_needs_no_passphrase(client, db):
    chart = make_chart(db, specialty="E/M", chart_number="EMRGNEW")
    db.commit()
    r = client.post("/practicelab/em/answer-key", json=_em_key_payload(chart.id, Specialty.EM))
    assert r.status_code == 200 and r.json()["created"] is True and r.json()["regraded"] == 0
