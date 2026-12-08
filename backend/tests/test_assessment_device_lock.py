"""
One browser sits an assessment paper at a time, and a trainer can hand it back.

Mirrors the PracticeLab and Auditor claim (services/session_claim): start,
answer and submit all claim the paper; another browser is refused with 409
until a trainer releases it; the release keeps the answers and the clock.
"""
from conftest import seed_question_pool

from models import AssessmentResponse, AssessmentSession, SessionEvent


def _one(client, db):
    seed_question_pool(db)
    gen = client.post("/assessment/generate", json={
        "assessment_name": "Lock", "batch_name": "W1",
        "coders": [{"coder_name": "Ann", "employee_id": "E1"}],
        "duration_minutes": 30, "total_questions": 5,
        "specialty_mix": [{"specialty": "IP-DRG", "pct": 1.0, "topic_filter": ""}],
        "difficulty_mode": "auto", "generated_by": "t", "save_config": False,
        "randomise": True,
    }).json()
    return gen["assessment_id"], gen["sessions"][0]["session_token"]


def _answer(client, token, device, idx=0, qid="x"):
    return client.post(f"/assessment/take/{token}/answer", json={
        "question_index": idx, "question_id": qid, "selected_answer": "A", "device": device})


def test_a_second_browser_is_refused_until_the_trainer_releases(client, db):
    aid, token = _one(client, db)
    start = client.post(f"/assessment/take/{token}/start", params={"device": "laptop"})
    assert start.status_code == 200
    qid = start.json()["questions"][0]["question_id"]
    assert _answer(client, token, "laptop", qid=qid).status_code == 200

    # The same code on another machine: refused at every step.
    assert client.post(f"/assessment/take/{token}/start", params={"device": "phone"}).status_code == 409
    assert _answer(client, token, "phone", qid=qid).status_code == 409
    assert client.post(f"/assessment/take/{token}/submit",
                       json={"auto_submitted": False, "device": "phone"}).status_code == 409

    rows = client.get(f"/assessment/{aid}/sessions").json()["sessions"]
    assert rows[0]["held"] is True

    sess = db.query(AssessmentSession).filter(AssessmentSession.session_token == token).first()
    ends = sess.time_limit_ends_at
    out = client.post(f"/assessment/sessions/{sess.id}/release", json={"released_by": "Tess"})
    assert out.status_code == 200
    db.expire_all()
    assert client.get(f"/assessment/{aid}/sessions").json()["sessions"][0]["held"] is False

    # The new browser carries on with the saved answer and the same clock.
    again = client.post(f"/assessment/take/{token}/start", params={"device": "phone"})
    assert again.status_code == 200
    assert again.json()["saved_answers"] == {"0": "A"}
    db.expire_all()
    sess = db.query(AssessmentSession).filter(AssessmentSession.session_token == token).first()
    assert sess.time_limit_ends_at == ends
    assert db.query(AssessmentResponse).filter(AssessmentResponse.session_id == sess.id).count() == 1

    # ...and now the old one is the stranger.
    assert _answer(client, token, "laptop", qid=qid).status_code == 409
    log = db.query(SessionEvent).filter(SessionEvent.module == "assessment",
                                        SessionEvent.batch_id == aid).all()
    assert [(e.action, e.actor, e.person) for e in log] == [("release", "Tess", "Ann")]


def test_an_old_page_that_sends_no_device_still_works(client, db):
    _, token = _one(client, db)
    assert client.post(f"/assessment/take/{token}/start").status_code == 200
    assert client.post(f"/assessment/take/{token}/submit", json={"auto_submitted": False}).status_code == 200


def test_release_of_an_unknown_session_is_404(client, db):
    assert client.post("/assessment/sessions/999999/release", json={}).status_code == 404
