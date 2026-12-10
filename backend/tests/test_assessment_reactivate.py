"""
Reactivating an expired assessment code: for someone back from leave, the
same ID and the same paper open again for SESSION_EXPIRY_HOURS from the
click. Only a paper nobody has started can be reactivated, and it is logged.
"""
from datetime import datetime, timedelta, timezone

from conftest import seed_question_pool
from models import AssessmentSession, SessionEvent


def _one_session(client, db):
    seed_question_pool(db)
    gen = client.post("/assessment/generate", json={
        "assessment_name": "Leave", "batch_name": "W1",
        "coders": [{"coder_name": "Ann", "employee_id": "E1"}],
        "duration_minutes": 30, "total_questions": 5,
        "specialty_mix": [{"specialty": "IP-DRG", "pct": 1.0, "topic_filter": ""}],
        "difficulty_mode": "auto", "generated_by": "t", "save_config": False, "randomise": True,
    }).json()
    token = gen["sessions"][0]["session_token"]
    sess = db.query(AssessmentSession).filter(AssessmentSession.session_token == token).one()
    return gen, token, sess


def _lapse(db, sess, status="expired"):
    sess.expires_at = datetime.now(timezone.utc) - timedelta(days=2)
    sess.status = status
    db.commit()


def test_an_expired_unstarted_code_opens_again_for_eight_hours(client, db):
    gen, token, sess = _one_session(client, db)
    _lapse(db, sess)
    assert client.post(f"/assessment/take/{token}/start", params={"device": "d"}).status_code == 410

    before = datetime.now(timezone.utc)
    r = client.post(f"/assessment/sessions/{sess.id}/reactivate", json={"reactivated_by": "Tess"})
    assert r.status_code == 200, r.text
    db.expire_all()
    s = db.query(AssessmentSession).filter(AssessmentSession.id == sess.id).one()
    assert s.status == "pending" and s.session_token == token
    exp = s.expires_at if s.expires_at.tzinfo else s.expires_at.replace(tzinfo=timezone.utc)
    assert before + timedelta(hours=7, minutes=59) <= exp <= datetime.now(timezone.utc) + timedelta(hours=8)

    st = client.post(f"/assessment/take/{token}/start", params={"device": "d"})
    assert st.status_code == 200, st.text
    ev = db.query(SessionEvent).filter_by(module="assessment", batch_id=gen["assessment_id"],
                                          action="reactivate").all()
    assert [(e.actor, e.person) for e in ev] == [("Tess", "Ann")]


def test_a_pending_code_past_its_window_counts_as_expired(client, db):
    """The sweep may not have run yet; the clock decides, not the status."""
    _, token, sess = _one_session(client, db)
    _lapse(db, sess, status="pending")
    r = client.post(f"/assessment/sessions/{sess.id}/reactivate", json={"reactivated_by": "Tess"})
    assert r.status_code == 200, r.text


def test_a_code_still_in_its_window_is_refused(client, db):
    _, _, sess = _one_session(client, db)
    r = client.post(f"/assessment/sessions/{sess.id}/reactivate", json={})
    assert r.status_code == 409
    assert db.query(SessionEvent).filter_by(action="reactivate").count() == 0


def test_a_started_paper_is_refused(client, db):
    _, token, sess = _one_session(client, db)
    client.post(f"/assessment/take/{token}/start", params={"device": "d"})
    db.expire_all()
    sess = db.query(AssessmentSession).filter(AssessmentSession.id == sess.id).one()
    _lapse(db, sess)
    r = client.post(f"/assessment/sessions/{sess.id}/reactivate", json={})
    assert r.status_code == 409 and "started" in r.json()["detail"]


def test_a_missing_session_is_404(client, db):
    assert client.post("/assessment/sessions/999999/reactivate", json={}).status_code == 404


def test_a_swept_expired_code_says_expired_rather_than_failing(client, db):
    """The sweep writes status "expired"; opening or starting it must read 410,
    not fall through to the start path and fail with no time limit set."""
    _, token, sess = _one_session(client, db)
    _lapse(db, sess)
    assert client.get(f"/assessment/take/{token}").status_code == 410
    assert client.post(f"/assessment/take/{token}/start", params={"device": "d"}).status_code == 410
