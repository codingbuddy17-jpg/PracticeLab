"""
Release results after the event — PracticeLab and Auditor (CR-024-Dec).

A batch made with results hidden can be released later by the trainer, for
everyone at once: those who have submitted see their results on reopening
their code, and anyone submitting afterwards sees theirs on submitting.
Release never waits for the whole batch and works on a closed batch. The
3-day window for reopening a submitted code counts from the later of the
submission and the release. Withdraw hides results at once, however they were
released, in one statement for the batch. Both are logged.
"""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import event, text

from conftest import make_chart
from models import AuditBatch, AuditSession, Specialty
from routers.practicelab_pkg.chart_grading import chart_regrade_impact
from services import results_release
from services.session_view_window import VIEW_DAYS
from test_practice_submission_phase3a import (
    _add_answer_key, _audit_chart, _audit_work, _coder_session, _entry, _truth,
)

SPEC = Specialty.IP_DRG


def _submit_coder(client, sess, chart_id):
    r = client.post(f"/practicelab/practice-sessions/{sess['session_id']}/submit",
                    json={"entries": [_entry(chart_id, SPEC)]})
    assert r.status_code == 200, r.text
    return r.json()


def _pl_batch(client, db, n):
    chart = make_chart(db, specialty=SPEC.value, chart_number=f"REL{n}")
    _add_answer_key(db, chart, SPEC)
    sess = _coder_session(client, SPEC, chart.id, show_results=False)
    return chart, sess


def _events(client, module_path):
    return [e["action"] for e in client.get(module_path).json()["events"]]


# ── The rule ──────────────────────────────────────────────────────────────────

def test_rule():
    sub = datetime(2026, 12, 1, tzinfo=timezone.utc)
    rel = sub + timedelta(days=5)
    assert results_release.visible(True, None)
    assert results_release.visible(False, rel)
    assert not results_release.visible(False, None)
    # On submit: the window starts at submission.
    assert results_release.view_start(True, None, sub) == sub
    # Released later: from the release.
    assert results_release.view_start(False, rel, sub) == rel
    # Released BEFORE this person submitted: from their submission.
    assert results_release.view_start(False, sub - timedelta(days=1), sub) == sub


# ── PracticeLab ───────────────────────────────────────────────────────────────

def test_practicelab_release_later_shows_results(client, db):
    chart, sess = _pl_batch(client, db, 1)
    body = _submit_coder(client, sess, chart.id)
    assert body["show_results"] is False and not body.get("results")
    hidden = client.get(f"/practicelab/practice-sessions/by-token/{sess['token']}").json()
    assert hidden["show_results"] is False and "results" not in hidden

    st = client.post(f"/practicelab/practice-sessions/batch/{sess['batch_id']}/release-results",
                     json={"trainer_name": "Priya"}).json()
    assert st["released_by"] == "Priya" and st["submitted"] == 1 and st["not_submitted"] == 0

    shown = client.get(f"/practicelab/practice-sessions/by-token/{sess['token']}").json()
    assert shown["show_results"] is True and shown["results"]

    listed = client.get(f"/practicelab/practice-sessions/batch/{sess['batch_id']}").json()
    assert listed["results"]["released_at"] and listed["results"]["on_submit"] is False
    acts = _events(client, f"/practicelab/batches/{sess['batch_id']}/session-events")
    assert "results-release" in acts
    # A key edit now warns that this coder's results are visible.
    assert chart_regrade_impact(db, chart.id)["released_to_coders"] == 1


def test_practicelab_late_submitter_sees_results_on_submit(client, db):
    chart, sess = _pl_batch(client, db, 2)
    client.post(f"/practicelab/practice-sessions/batch/{sess['batch_id']}/release-results",
                json={"trainer_name": "Priya"})
    body = _submit_coder(client, sess, chart.id)
    assert body["show_results"] is True and body["results"]


def test_practicelab_window_counts_from_a_later_release(client, db):
    chart, sess = _pl_batch(client, db, 3)
    _submit_coder(client, sess, chart.id)
    old = datetime.utcnow() - timedelta(days=VIEW_DAYS, hours=2)
    db.execute(text("UPDATE practice_sessions SET submitted_at=:t WHERE id=:i"),
               {"t": old, "i": sess["session_id"]})
    db.commit()
    url = f"/practicelab/practice-sessions/by-token/{sess['token']}"
    assert client.get(url).status_code == 410
    client.post(f"/practicelab/practice-sessions/batch/{sess['batch_id']}/release-results",
                json={"trainer_name": "Priya"})
    assert client.get(url).status_code == 200
    # And closes VIEW_DAYS after the release.
    db.execute(text("UPDATE batches SET results_released_at=:t WHERE id=:b"),
               {"t": old, "b": sess["batch_id"]})
    db.commit()
    assert client.get(url).status_code == 410


def test_practicelab_unreleased_window_is_unchanged(client, db):
    chart, sess = _pl_batch(client, db, 4)
    _submit_coder(client, sess, chart.id)
    db.execute(text("UPDATE practice_sessions SET submitted_at=:t WHERE id=:i"),
               {"t": datetime.utcnow() - timedelta(days=VIEW_DAYS, hours=2), "i": sess["session_id"]})
    db.commit()
    assert client.get(f"/practicelab/practice-sessions/by-token/{sess['token']}").status_code == 410


def test_practicelab_withdraw_hides_on_submit_results_in_one_statement(client, db, engine):
    chart = make_chart(db, specialty=SPEC.value, chart_number="REL5")
    _add_answer_key(db, chart, SPEC)
    sess = _coder_session(client, SPEC, chart.id, show_results=True)
    _submit_coder(client, sess, chart.id)
    url = f"/practicelab/practice-sessions/by-token/{sess['token']}"
    assert client.get(url).json()["show_results"] is True

    rows = []

    def count(conn, cursor, statement, params, context, executemany):
        if "practice_sessions" in statement and statement.lstrip().upper().startswith("UPDATE"):
            rows.append(len(params) if executemany else 1)
    event.listen(engine, "before_cursor_execute", count)
    try:
        st = client.post(f"/practicelab/practice-sessions/batch/{sess['batch_id']}/withdraw-results",
                         json={"trainer_name": "Priya"}).json()
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert sum(rows) == 1
    assert st["on_submit"] is False and st["released_at"] is None
    assert client.get(url).json()["show_results"] is False
    assert "results-withdraw" in _events(client, f"/practicelab/batches/{sess['batch_id']}/session-events")


def test_practicelab_release_on_a_closed_batch(client, db):
    chart, sess = _pl_batch(client, db, 6)
    _submit_coder(client, sess, chart.id)
    assert client.post(f"/practicelab/batches/{sess['batch_id']}/close",
                       json={"closed_by": "Priya"}).status_code == 200
    r = client.post(f"/practicelab/practice-sessions/batch/{sess['batch_id']}/release-results",
                    json={"trainer_name": "Priya"})
    assert r.status_code == 200
    assert client.get(f"/practicelab/practice-sessions/by-token/{sess['token']}").json()["show_results"] is True


def test_practicelab_release_unknown_batch(client):
    assert client.post("/practicelab/practice-sessions/batch/999999/release-results",
                       json={"trainer_name": "x"}).status_code == 404


# ── Auditor ───────────────────────────────────────────────────────────────────

def _hidden_audit_batch(client, db, n):
    chart = _audit_chart(db, 900 + n)
    created = client.post("/auditor/batches", json={
        "name": f"Release {n}", "specialty": "IP-DRG", "charts_per_auditor": 1,
        "auditors": [{"name": "Auditor One", "emp_id": "AUD-1"}], "created_by": "QA",
        "allocation_mode": "guided", "clean_share": 0, "show_results_to_auditor": False,
    })
    batch_id = created.json()["batch_id"]
    token = client.post(f"/auditor/batches/{batch_id}/run-allocation",
                        json={"manual_chart_ids": [chart.id], "run_by": "QA"}).json()["access_codes"][0]["token"]
    opened = client.get(f"/auditor/sessions/by-token/{token}").json()
    return {**opened, "batch_id": batch_id, "token": token}


def _submit_auditor(client, opened):
    r = client.post(f"/auditor/sessions/{opened['session_id']}/submit",
                    json=_audit_work(opened, _truth(client, opened["batch_id"])))
    assert r.status_code == 200, r.text
    return r.json()


def test_auditor_release_later_shows_results(client, db):
    opened = _hidden_audit_batch(client, db, 1)
    body = _submit_auditor(client, opened)
    assert body["show_results"] is False and body["summary"] is None and body["results"] == []
    url = f"/auditor/sessions/by-token/{opened['token']}"
    hidden = client.get(url).json()
    assert hidden["show_results"] is False and hidden["summary"] is None

    st = client.post(f"/auditor/batches/{opened['batch_id']}/release-results",
                     json={"trainer_name": "Priya"}).json()
    assert st["submitted"] == 1 and st["released_by"] == "Priya"
    shown = client.get(url).json()
    assert shown["show_results"] is True and shown["summary"]["audit_score"] == 100.0
    assert client.get(f"/auditor/batches/{opened['batch_id']}").json()["results"]["released_at"]
    assert "results-release" in _events(client, f"/auditor/batches/{opened['batch_id']}/session-events")


def test_auditor_late_submitter_sees_results_on_submit(client, db):
    opened = _hidden_audit_batch(client, db, 2)
    client.post(f"/auditor/batches/{opened['batch_id']}/release-results", json={"trainer_name": "Priya"})
    body = _submit_auditor(client, opened)
    assert body["show_results"] is True and body["summary"]["audit_score"] == 100.0


def test_auditor_window_counts_from_a_later_release(client, db):
    opened = _hidden_audit_batch(client, db, 3)
    _submit_auditor(client, opened)
    sess = db.query(AuditSession).filter(AuditSession.id == opened["session_id"]).one()
    sess.submitted_at = datetime.now(timezone.utc) - timedelta(days=VIEW_DAYS, hours=2)
    db.commit()
    url = f"/auditor/sessions/by-token/{opened['token']}"
    assert client.get(url).status_code == 410
    client.post(f"/auditor/batches/{opened['batch_id']}/release-results", json={"trainer_name": "Priya"})
    assert client.get(url).status_code == 200


def test_auditor_withdraw_hides_on_submit_results_in_one_statement(client, db, engine):
    opened = _hidden_audit_batch(client, db, 4)
    batch = db.query(AuditBatch).filter(AuditBatch.id == opened["batch_id"]).one()
    batch.show_results_to_auditor = True
    db.query(AuditSession).filter(AuditSession.batch_id == batch.id).update(
        {AuditSession.show_results_to_auditor: True})
    db.commit()
    _submit_auditor(client, opened)
    url = f"/auditor/sessions/by-token/{opened['token']}"
    assert client.get(url).json()["show_results"] is True

    rows = []

    def count(conn, cursor, statement, params, context, executemany):
        if "audit_sessions" in statement and statement.lstrip().upper().startswith("UPDATE"):
            rows.append(len(params) if executemany else 1)
    event.listen(engine, "before_cursor_execute", count)
    try:
        st = client.post(f"/auditor/batches/{opened['batch_id']}/withdraw-results",
                         json={"trainer_name": "Priya"}).json()
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert sum(rows) == 1
    assert st["on_submit"] is False and st["released_at"] is None
    assert client.get(url).json()["show_results"] is False
    assert "results-withdraw" in _events(client, f"/auditor/batches/{opened['batch_id']}/session-events")


def test_auditor_release_on_a_closed_batch(client, db):
    opened = _hidden_audit_batch(client, db, 5)
    _submit_auditor(client, opened)
    batch = db.query(AuditBatch).filter(AuditBatch.id == opened["batch_id"]).one()
    from models import BatchStatus
    batch.status = BatchStatus.CLOSED
    db.commit()
    assert client.post(f"/auditor/batches/{opened['batch_id']}/release-results",
                       json={"trainer_name": "Priya"}).status_code == 200
    assert client.get(f"/auditor/sessions/by-token/{opened['token']}").json()["show_results"] is True
