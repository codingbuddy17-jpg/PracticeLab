"""
Deleting an assessment's issued codes (user, 2026-12).

Passphrase-gated like deleting the assessment itself, and refused once ANYONE
has started — not merely once someone has submitted. Before this, a sitting
with people mid-paper and nobody finished could be wiped, codes and saved
answers with it, by anyone who could reach the API.
"""
from datetime import datetime, timedelta, timezone

from conftest import make_question
from models import AssessmentSession, AssessmentResponse

H = {"X-Admin-Passphrase": "test-passphrase"}


def _issue(client, db, n=3):
    for i in range(4):
        make_question(db, specialty="IP-DRG", topic="Sepsis", text=f"Q{i}")
    db.commit()
    r = client.post("/assessment/generate", json={
        "assessment_name": "Delete me", "duration_minutes": 30, "total_questions": 2,
        "coders": [{"coder_name": f"C{i}", "employee_id": f"E{i}"} for i in range(n)],
        "specialty_mix": [{"specialty": "IP-DRG", "pct": 1.0, "topic_filter": ""}],
        "difficulty_mode": "auto", "generated_by": "trainer", "save_config": False,
        "randomise": True, "batch_name": "B",
    })
    assert r.status_code == 200, r.text
    return r.json()["assessment_id"], [s["session_token"] for s in r.json()["sessions"]]


def _remaining(db, aid):
    db.expire_all()
    return db.query(AssessmentSession).filter(AssessmentSession.assessment_id == aid).count()


def test_needs_the_passphrase(client, db):
    aid, _ = _issue(client, db)
    assert client.delete(f"/assessment/{aid}/sessions").status_code == 403
    assert client.delete(f"/assessment/{aid}/sessions",
                         headers={"X-Admin-Passphrase": "wrong"}).status_code == 403
    assert _remaining(db, aid) == 3


def test_deletes_unstarted_codes_and_logs_who(client, db):
    aid, _ = _issue(client, db)
    r = client.delete(f"/assessment/{aid}/sessions", params={"deleted_by": "Asha"}, headers=H)
    assert r.status_code == 200 and r.json() == {"deleted": True, "sessions": 3}
    assert _remaining(db, aid) == 0
    [ev] = client.get(f"/assessment/{aid}/session-events").json()["events"]
    assert ev["action"] == "delete-sessions" and ev["actor"] == "Asha"
    assert "3 issued codes" in ev["details"]


def test_refused_once_one_person_has_started_though_nobody_submitted(client, db):
    aid, codes = _issue(client, db)
    assert client.post(f"/assessment/take/{codes[1]}/start").status_code == 200
    r = client.delete(f"/assessment/{aid}/sessions", headers=H)
    assert r.status_code == 409
    assert "1 of 3 people have already started" in r.json()["detail"]
    assert _remaining(db, aid) == 3


def test_a_saved_answer_refuses_it_even_if_the_status_is_stale(client, db):
    aid, codes = _issue(client, db)
    started = client.post(f"/assessment/take/{codes[0]}/start").json()
    q = started["questions"][0]
    client.post(f"/assessment/take/{codes[0]}/answer", json={
        "question_index": 0, "question_id": q["question_id"], "selected_answer": "A"})
    s = db.query(AssessmentSession).filter(AssessmentSession.session_token == codes[0]).first()
    s.status, s.started_at = "pending", None          # the flags lie; the answer does not
    db.commit()
    assert db.query(AssessmentResponse).filter(AssessmentResponse.session_id == s.id).count() == 1
    assert client.delete(f"/assessment/{aid}/sessions", headers=H).status_code == 409
    assert _remaining(db, aid) == 3


def test_codes_that_lapsed_unused_can_still_be_deleted(client, db):
    aid, _ = _issue(client, db)
    past = datetime.now(timezone.utc) - timedelta(days=1)
    for s in db.query(AssessmentSession).filter(AssessmentSession.assessment_id == aid):
        s.expires_at = past
    db.commit()
    r = client.delete(f"/assessment/{aid}/sessions", headers=H)
    assert r.status_code == 200, r.text
    assert _remaining(db, aid) == 0
