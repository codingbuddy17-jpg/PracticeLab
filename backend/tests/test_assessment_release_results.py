"""
Release results later, from the Sessions tab (CR-023-Dec).

Before this, whether a coder saw their mark was fixed when the paper was
generated, and nothing could change it afterwards. Now a trainer can release
results at any point — usually once the sitting is over, never waiting on
absentees — and withdraw them again.

Released, a coder sees their score and the questions they got wrong with the
correct answer, given as option TEXT from their own shuffled paper. The score
stays for good; the review closes REVIEW_DAYS after it became visible to that
coder, because papers are reused and the review names the key.
"""
import json
from datetime import timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.orm.attributes import flag_modified

from conftest import seed_question_pool
from models import AssessmentSession, GeneratedAssessment, GeneratedAssessmentStudent
from services import assessment_release
from services.timeutil import utc_now


def _paper(client, db, coders=("Alice",), show=False):
    seed_question_pool(db)
    gen = client.post("/assessment/generate", json={
        "assessment_name": "Release", "batch_name": "W1",
        "coders": [{"coder_name": c, "employee_id": f"E{i}"} for i, c in enumerate(coders)],
        "duration_minutes": 30, "total_questions": 4,
        "specialty_mix": [{"specialty": "IP-DRG", "pct": 1.0, "topic_filter": ""}],
        "difficulty_mode": "auto", "generated_by": "t",
        "save_config": False, "randomise": True, "pass_threshold": 75,
        "show_results_to_coder": show,
    }).json()
    return gen["assessment_id"], [s["session_token"] for s in gen["sessions"]]


def _frozen(db, token):
    sess = db.query(AssessmentSession).filter(AssessmentSession.session_token == token).first()
    slot = db.query(GeneratedAssessmentStudent).filter(
        GeneratedAssessmentStudent.id == sess.student_slot_id).first()
    qs = slot.questions_json
    return sess, slot, (json.loads(qs) if isinstance(qs, str) else qs)


def _sit(client, db, token, right=(0, 1)):
    """Answer the questions at the indexes in `right` correctly, the rest wrongly."""
    started = client.post(f"/assessment/take/{token}/start").json()
    _, _, qs = _frozen(db, token)
    for i, q in enumerate(started["questions"]):
        key = qs[i]["correct_answer"]
        pick = key if i in right else next(l for l in "ABCD" if l != key)
        client.post(f"/assessment/take/{token}/answer", json={
            "question_index": i, "question_id": q["question_id"], "selected_answer": pick})
    return client.post(f"/assessment/take/{token}/submit", json={"auto_submitted": False}).json()


def _release(client, aid, who="Harish"):
    r = client.post(f"/assessment/{aid}/release-results", json={"trainer_name": who})
    assert r.status_code == 200, r.text
    return r.json()


def test_nothing_until_released_then_score_and_wrong_answers(client, db):
    aid, (tok,) = _paper(client, db)
    out = _sit(client, db, tok, right=(0, 1))
    assert out["result"] is None
    assert client.get(f"/assessment/take/{tok}").json()["result"] is None

    _release(client, aid)
    res = client.get(f"/assessment/take/{tok}").json()["result"]
    assert res["score_pct"] == 50.0 and res["correct_count"] == 2
    assert [r["number"] for r in res["review"]] == [3, 4]

    _, _, qs = _frozen(db, tok)
    for row in res["review"]:
        q = qs[row["number"] - 1]
        # Text from the coder's own shuffled paper, never a letter.
        assert row["correct_answer"] == q["option_" + q["correct_answer"].lower()]
        assert row["your_answer"] and row["your_answer"] != row["correct_answer"]
        assert row["question_text"] == q["question_text"]
        assert len(row["correct_answer"]) > 1
    assert res["review_until"] and res["review_closed"] is False


def test_release_does_not_wait_for_absentees(client, db):
    aid, (a, b) = _paper(client, db, coders=("Alice", "Bob"))
    _sit(client, db, a)
    rel = _release(client, aid)
    assert rel["submitted"] == 1 and rel["not_submitted"] == 1
    assert client.get(f"/assessment/take/{a}").json()["result"] is not None
    # Bob submits after the release and sees his result on submitting.
    late = _sit(client, db, b, right=())
    assert late["result"]["score_pct"] == 0.0 and len(late["result"]["review"]) == 4


def test_the_review_closes_after_its_window_and_the_score_stays(client, db, monkeypatch):
    aid, (tok,) = _paper(client, db)
    _sit(client, db, tok)
    _release(client, aid)
    later = utc_now() + timedelta(days=assessment_release.REVIEW_DAYS, minutes=1)
    monkeypatch.setattr(assessment_release, "utc_now", lambda: later)
    res = client.get(f"/assessment/take/{tok}").json()["result"]
    assert res["score_pct"] == 50.0
    assert res["review"] is None and res["review_closed"] is True


def test_a_late_release_starts_the_window_from_the_release(client, db):
    """Submitted ten days ago, released today: the review is open now."""
    aid, (tok,) = _paper(client, db)
    _sit(client, db, tok)
    sess, _, _ = _frozen(db, tok)
    sess.submitted_at = utc_now() - timedelta(days=10)
    db.commit()
    _release(client, aid)
    res = client.get(f"/assessment/take/{tok}").json()["result"]
    assert res["review"] is not None and len(res["review"]) == 2


def test_on_submit_counts_from_each_coders_own_submission(client, db, monkeypatch):
    _, (tok,) = _paper(client, db, show=True)
    out = _sit(client, db, tok)
    assert len(out["result"]["review"]) == 2
    later = utc_now() + timedelta(days=assessment_release.REVIEW_DAYS, minutes=1)
    monkeypatch.setattr(assessment_release, "utc_now", lambda: later)
    assert client.get(f"/assessment/take/{tok}").json()["result"]["review"] is None


def test_withdraw_hides_everything_however_it_was_released(client, db):
    aid, (tok,) = _paper(client, db, show=True)
    _sit(client, db, tok)
    _release(client, aid)
    assert client.post(f"/assessment/{aid}/withdraw-results",
                       json={"trainer_name": "Harish"}).status_code == 200
    assert client.get(f"/assessment/take/{tok}").json()["result"] is None
    db.expire_all()
    paper = db.query(GeneratedAssessment).filter(GeneratedAssessment.id == aid).first()
    assert paper.show_results_to_coder is False and paper.results_released_at is None


def test_voided_and_overridden_questions_are_not_listed(client, db):
    aid, (tok,) = _paper(client, db)
    _sit(client, db, tok, right=())
    sess, slot, qs = _frozen(db, tok)
    qs[0]["voided"] = True
    slot.questions_json = qs
    flag_modified(slot, "questions_json")
    db.execute(text("UPDATE assessment_responses SET override_is_correct = TRUE "
                    "WHERE session_id = :s AND question_index = 1"), {"s": sess.id})
    db.commit()
    _release(client, aid)
    res = client.get(f"/assessment/take/{tok}").json()["result"]
    assert [r["number"] for r in res["review"]] == [3, 4]


def test_an_unanswered_question_is_listed_with_no_answer(client, db):
    aid, (tok,) = _paper(client, db)
    client.post(f"/assessment/take/{tok}/start")
    client.post(f"/assessment/take/{tok}/submit", json={"auto_submitted": False})
    _release(client, aid)
    rows = client.get(f"/assessment/take/{tok}").json()["result"]["review"]
    assert len(rows) == 4 and all(r["your_answer"] is None and r["correct_answer"] for r in rows)


def test_the_sitting_never_carries_the_key(client, db):
    """Released or not, the paper sent to a coder still sitting has no answers."""
    aid, (a, b) = _paper(client, db, coders=("Alice", "Bob"))
    _sit(client, db, a)
    _release(client, aid)
    blob = json.dumps(client.post(f"/assessment/take/{b}/start").json())
    assert "correct_answer" not in blob and "review" not in blob


def test_sessions_list_reports_the_release_and_each_window(client, db):
    aid, (a, b) = _paper(client, db, coders=("Alice", "Bob"))
    _sit(client, db, a)
    before = client.get(f"/assessment/{aid}/sessions").json()
    assert before["results"]["released_at"] is None and before["results"]["on_submit"] is False
    assert before["results"]["submitted"] == 1 and before["results"]["not_submitted"] == 1
    _release(client, aid, who="Harish")
    after = client.get(f"/assessment/{aid}/sessions").json()
    assert after["results"]["released_by"] == "Harish" and after["results"]["released_at"]
    until = {r["coder_name"]: r["review_until"] for r in after["sessions"]}
    assert until["Alice"] and until["Bob"] is None


def test_release_and_withdraw_are_logged_with_the_trainer(client, db):
    aid, (tok,) = _paper(client, db)
    _sit(client, db, tok)
    _release(client, aid, who="Harish")
    client.post(f"/assessment/{aid}/withdraw-results", json={"trainer_name": "Harish"})
    ev = client.get(f"/assessment/{aid}/session-events").json()["events"]
    acts = [(e["action"], e["actor"]) for e in ev]
    assert ("results-release", "Harish") in acts and ("results-withdraw", "Harish") in acts
    assert any("1 submitted" in (e["details"] or "") for e in ev)


def test_unknown_assessment_is_404(client, db):
    assert client.post("/assessment/999999/release-results", json={}).status_code == 404
