"""
Reissuing an access code, in all three modules: the new code opens the same
session with its work, the old code is dead, the hold is cleared, and the
batch log records it.
"""
import json

from sqlalchemy import text

from conftest import seed_question_pool
from models import AssessmentSession, AuditSession, SessionEvent
from test_practice_submission_phase3a import _audit_batch, _audit_chart


def test_practicelab_reissue(client, db):
    from models import Batch, BatchStatus, Chart, ChartStatus, Difficulty, Specialty
    c = Chart(chart_number="IP901", specialty=Specialty.IP_DRG, category="C",
              difficulty=Difficulty.INTERMEDIATE, status=ChartStatus.ACTIVE, uploaded_by="t")
    b = Batch(name="Re", specialty=Specialty.IP_DRG, status=BatchStatus.OPEN,
              created_by="t", charts_per_coder=1, is_direct_assignment=False,
              use_weighted=True, use_dpo=False, force_closed=False)
    db.add_all([c, b]); db.commit()
    db.execute(text("""INSERT INTO practice_sessions
        (batch_id, coder_name, specialty, token, chart_ids, status)
        VALUES (:b,'Asha','IP-DRG','PRC-OLDC1234',:ci,'in_progress')"""),
        {"b": b.id, "ci": json.dumps([c.id])})
    db.commit()
    sid = client.get("/practicelab/practice-sessions/by-token/PRC-OLDC1234",
                     params={"device": "leaked"}).json()["session_id"]
    client.post(f"/practicelab/practice-sessions/{sid}/save-draft", json={
        "device": "leaked", "entries": [{"chart_id": c.id, "pdx_code": "J18.9", "pdx_poa": "Y",
                                          "sdx": [], "pcs": [], "cpt": []}]})

    out = client.post(f"/practicelab/practice-sessions/{sid}/reissue", json={"reissued_by": "Tess"}).json()
    assert out["old_token"] == "PRC-OLDC1234" and out["token"].startswith("PRC-") and out["token"] != out["old_token"]
    assert client.get("/practicelab/practice-sessions/by-token/PRC-OLDC1234").status_code == 404
    # A new browser gets straight in: the hold went with the old code.
    r = client.get(f"/practicelab/practice-sessions/by-token/{out['token']}", params={"device": "hers"})
    assert r.status_code == 200 and r.json()["session_id"] == sid
    draft = db.execute(text("SELECT pdx_code FROM practice_chart_drafts WHERE session_id=:s"),
                       {"s": sid}).fetchone()
    assert draft[0] == "J18.9"
    ev = db.query(SessionEvent).filter_by(module="practicelab", batch_id=b.id).all()
    assert [(e.action, e.actor, e.person) for e in ev] == [("reissue", "Tess", "Asha")]
    assert "PRC-OLDC1234" in ev[0].details


def test_auditor_reissue(client, db):
    chart = _audit_chart(db, 71)
    opened = _audit_batch(client, [chart.id], clean_share=0)
    sess = db.query(AuditSession).filter(AuditSession.id == opened["session_id"]).one()
    old = sess.token
    client.get(f"/auditor/sessions/by-token/{old}", params={"device": "leaked"})
    out = client.post(f"/auditor/sessions/{sess.id}/reissue", json={"reissued_by": "Tess"}).json()
    assert out["token"].startswith("AUD-") and out["token"] != old
    assert client.get(f"/auditor/sessions/by-token/{old}").status_code == 404
    r = client.get(f"/auditor/sessions/by-token/{out['token']}", params={"device": "hers"})
    assert r.status_code == 200 and r.json()["session_id"] == sess.id
    codes = client.get(f"/auditor/batches/{opened['batch_id']}").json()["tokens_by_cycle"]
    assert [c["token"] for cs in codes.values() for c in cs] == [out["token"]]
    assert db.query(SessionEvent).filter_by(module="auditor", action="reissue").count() == 1


def test_assessment_reissue_keeps_answers_and_the_clock(client, db):
    seed_question_pool(db)
    gen = client.post("/assessment/generate", json={
        "assessment_name": "Re", "batch_name": "W1",
        "coders": [{"coder_name": "Ann", "employee_id": "E1"}],
        "duration_minutes": 30, "total_questions": 5,
        "specialty_mix": [{"specialty": "IP-DRG", "pct": 1.0, "topic_filter": ""}],
        "difficulty_mode": "auto", "generated_by": "t", "save_config": False, "randomise": True,
    }).json()
    old = gen["sessions"][0]["session_token"]
    st = client.post(f"/assessment/take/{old}/start", params={"device": "leaked"}).json()
    client.post(f"/assessment/take/{old}/answer", json={
        "question_index": 0, "question_id": st["questions"][0]["question_id"],
        "selected_answer": "B", "device": "leaked"})
    sess = db.query(AssessmentSession).filter(AssessmentSession.session_token == old).one()
    ends, expires = sess.time_limit_ends_at, sess.expires_at

    out = client.post(f"/assessment/sessions/{sess.id}/reissue", json={"reissued_by": "Tess"}).json()
    assert out["token"].startswith("ASM-") and out["token"] != old
    assert client.get(f"/assessment/take/{old}").status_code == 404
    again = client.post(f"/assessment/take/{out['token']}/start", params={"device": "hers"})
    assert again.status_code == 200 and again.json()["saved_answers"] == {"0": "B"}
    db.expire_all()
    sess = db.query(AssessmentSession).filter(AssessmentSession.id == sess.id).one()
    assert sess.time_limit_ends_at == ends and sess.expires_at == expires
    assert db.query(SessionEvent).filter_by(module="assessment", batch_id=gen["assessment_id"],
                                            action="reissue").count() == 1


def test_reissue_of_a_missing_session_is_404(client, db):
    for url in ("/practicelab/practice-sessions/999999/reissue",
                "/auditor/sessions/999999/reissue", "/assessment/sessions/999999/reissue"):
        assert client.post(url, json={}).status_code == 404, url


def test_the_activity_list_pages_and_counts_the_whole_batch(client, db):
    """Counted in SQL over the whole batch, not the loaded page."""
    from services import session_events
    for i in range(30):
        session_events.record(db, "auditor", 4242, "release", actor="T", person=f"P{i}")
    session_events.record(db, "auditor", 9999, "release", actor="T", person="other batch")
    db.commit()
    first = client.get("/auditor/batches/4242/session-events", params={"limit": 20}).json()
    assert first["total"] == 30 and len(first["events"]) == 20
    assert first["events"][0]["person"] == "P29"          # newest first
    rest = client.get("/auditor/batches/4242/session-events", params={"limit": 20, "offset": 20}).json()
    assert len(rest["events"]) == 10
    for url in ("/practicelab/batches/4242/session-events", "/assessment/4242/session-events"):
        assert client.get(url).json()["total"] == 0, url
