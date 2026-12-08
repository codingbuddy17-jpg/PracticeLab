"""
Auditor sessions: the trainer can see a held session and release it, the
release is logged, and only the holding browser may submit.
"""
from test_practice_submission_phase3a import _audit_batch, _audit_chart, _audit_work

from models import SessionEvent


def _held(client, db):
    chart = _audit_chart(db, 61)
    opened = _audit_batch(client, [chart.id], clean_share=0)
    from models import AuditSession
    sess = db.query(AuditSession).filter(AuditSession.id == opened["session_id"]).one()
    r = client.get(f"/auditor/sessions/by-token/{sess.token}", params={"device": "old-browser"})
    assert r.status_code == 200, r.text
    return opened, sess.token


def test_the_trainer_sees_the_hold_and_releases_it(client, db):
    opened, token = _held(client, db)
    assert client.get(f"/auditor/sessions/by-token/{token}",
                      params={"device": "new-browser"}).status_code == 409
    codes = client.get(f"/auditor/batches/{opened['batch_id']}").json()["tokens_by_cycle"]
    row = next(c for cs in codes.values() for c in cs)
    assert row["held"] is True

    assert client.post(f"/auditor/sessions/{opened['session_id']}/release",
                       json={"released_by": "Tess"}).status_code == 200
    assert client.get(f"/auditor/sessions/by-token/{token}",
                      params={"device": "new-browser"}).status_code == 200
    ev = db.query(SessionEvent).filter(SessionEvent.module == "auditor",
                                       SessionEvent.batch_id == opened["batch_id"]).all()
    assert [(e.action, e.actor, e.person) for e in ev] == [("release", "Tess", "Auditor One")]


def test_only_the_holding_browser_submits(client, db):
    opened, _token = _held(client, db)
    work = _audit_work(opened, {}, perfect=False)
    r = client.post(f"/auditor/sessions/{opened['session_id']}/submit",
                    json={**work, "device": "someone-else"})
    assert r.status_code == 409, r.text
    r = client.post(f"/auditor/sessions/{opened['session_id']}/submit",
                    json={**work, "device": "old-browser"})
    assert r.status_code == 200, r.text
