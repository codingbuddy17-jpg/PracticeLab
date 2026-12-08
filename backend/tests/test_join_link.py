"""
The join link (services/join_link): an add-on that LOOKS UP a person's own
existing code by employee ID + PIN. It never creates or changes a code.
"""
import json
from datetime import timedelta

from sqlalchemy import text

from conftest import seed_question_pool
from models import AssessmentSession, JoinWindow, SessionEvent
from services import join_link
from test_practice_submission_phase3a import _audit_batch, _audit_chart


def _assessment(client, db, people=(("Ann", "E1"), ("Ben", "E2"), ("Cal", None))):
    seed_question_pool(db)
    gen = client.post("/assessment/generate", json={
        "assessment_name": "Join", "batch_name": "W1",
        "coders": [{"coder_name": n, "employee_id": e} for n, e in people],
        "duration_minutes": 30, "total_questions": 5,
        "specialty_mix": [{"specialty": "IP-DRG", "pct": 1.0, "topic_filter": ""}],
        "difficulty_mode": "auto", "generated_by": "t", "save_config": False, "randomise": True,
    }).json()
    return gen["assessment_id"], {s["coder_name"]: s["session_token"] for s in gen["sessions"]}


def _open(client, module, bid):
    st = client.post(f"/joining/manage/{module}/{bid}/open", json={"by": "Tess"}).json()
    assert st["open"] and len(st["pin"]) == 6 and st["link_code"]
    return st


def test_assessment_join_returns_the_persons_own_code_and_nothing_else(client, db):
    aid, tokens = _assessment(client, db)
    before = {s.id: s.session_token for s in db.query(AssessmentSession).filter_by(assessment_id=aid)}
    st = _open(client, "assessment", aid)
    info = client.get(f"/joining/{st['link_code']}").json()
    assert info == {"module": "assessment", "batch_name": "Join", "open": True}
    assert "pin" not in json.dumps(info)

    r = client.post(f"/joining/{st['link_code']}", json={"emp_id": " e1 ", "pin": st["pin"], "device": "dev-ann1"})
    assert r.status_code == 200, r.text
    assert r.json() == {"name": "Ann", "token": tokens["Ann"], "module": "assessment",
                        "path": f"/take-assessment/{tokens['Ann']}"}
    # Codes are looked up, never made or changed.
    db.expire_all()
    assert {s.id: s.session_token for s in db.query(AssessmentSession).filter_by(assessment_id=aid)} == before


def test_refusals_are_specific_and_logged(client, db):
    aid, _ = _assessment(client, db)
    st = _open(client, "assessment", aid)
    link = st["link_code"]
    assert client.post(f"/joining/{link}", json={"emp_id": "E1", "pin": "000000x"}).status_code == 403
    assert client.post(f"/joining/{link}", json={"emp_id": "NOPE", "pin": st["pin"]}).status_code == 404
    assert client.post(f"/joining/{link}", json={"emp_id": "", "pin": st["pin"]}).status_code == 400
    ev = db.query(SessionEvent).filter_by(module="assessment", batch_id=aid, action="join-refused").all()
    assert len(ev) == 2 and ev[0].details.startswith("Wrong PIN") and "not on this batch" in ev[1].details
    status = client.get(f"/joining/manage/assessment/{aid}").json()
    assert status["refused"] == 2
    # Cal has no employee ID: counted as needing a code by hand.
    assert status["with_employee_id"] == 2 and status["without_employee_id"] == 1
    assert status["joined"] == 0 and status["not_joined"] == 2


def test_a_second_join_from_another_browser_is_flagged(client, db):
    aid, tokens = _assessment(client, db)
    st = _open(client, "assessment", aid)
    for dev in ("dev-ann1", "dev-ann1", "dev-other"):
        assert client.post(f"/joining/{st['link_code']}",
                           json={"emp_id": "E1", "pin": st["pin"], "device": dev}).status_code == 200
    acts = [(e.action, "different browser" in (e.details or "")) for e in
            db.query(SessionEvent).filter(SessionEvent.module == "assessment",
                                          SessionEvent.action.in_(("join", "join-again")))
            .order_by(SessionEvent.id)]
    assert acts == [("join", False), ("join-again", False), ("join-again", True)]
    status = client.get(f"/joining/manage/assessment/{aid}").json()
    assert status["joined"] == 1 and status["flagged"] == 1


def test_closing_or_reopening_kills_the_old_link_and_pin(client, db):
    aid, _ = _assessment(client, db)
    first = _open(client, "assessment", aid)
    second = _open(client, "assessment", aid)
    assert first["link_code"] != second["link_code"]
    assert client.post(f"/joining/{first['link_code']}",
                       json={"emp_id": "E1", "pin": first["pin"]}).status_code == 410
    client.post(f"/joining/manage/assessment/{aid}/close", json={"by": "Tess"})
    assert client.get(f"/joining/{second['link_code']}").json()["open"] is False
    assert client.post(f"/joining/{second['link_code']}",
                       json={"emp_id": "E1", "pin": second["pin"]}).status_code == 410
    assert client.get(f"/joining/manage/assessment/{aid}").json()["open"] is False


def test_it_expires_on_its_own_after_12_hours(client, db):
    aid, _ = _assessment(client, db)
    st = _open(client, "assessment", aid)
    w = db.query(JoinWindow).filter_by(link_code=st["link_code"]).one()
    w.expires_at = w.expires_at - timedelta(hours=join_link.OPEN_HOURS, minutes=1)
    db.commit()
    assert client.post(f"/joining/{st['link_code']}",
                       json={"emp_id": "E1", "pin": st["pin"]}).status_code == 410
    assert client.get(f"/joining/manage/assessment/{aid}").json()["open"] is False


def test_guessing_the_pin_stops_working(client, db, monkeypatch):
    monkeypatch.setattr(join_link, "MAX_WRONG_PINS", 3)
    aid, _ = _assessment(client, db)
    st = _open(client, "assessment", aid)
    for _ in range(3):
        client.post(f"/joining/{st['link_code']}", json={"emp_id": "E1", "pin": "999999x"})
    r = client.post(f"/joining/{st['link_code']}", json={"emp_id": "E1", "pin": st["pin"]})
    assert r.status_code == 429


def test_an_unknown_link_is_404(client, db):
    assert client.get("/joining/NOSUCHLINK").status_code == 404
    assert client.post("/joining/NOSUCHLINK", json={"emp_id": "E1", "pin": "1"}).status_code == 404


def test_auditor_join_gives_the_current_cycles_code(client, db):
    chart = _audit_chart(db, 120)
    opened = _audit_batch(client, [chart.id], clean_share=0)
    bid = opened["batch_id"]
    st = _open(client, "auditor", bid)
    r = client.post(f"/joining/{st['link_code']}", json={"emp_id": "aud-1", "pin": st["pin"]})
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Auditor One" and r.json()["path"].startswith("/audit/AUD-")


def test_practicelab_join_reads_the_emp_id_from_the_roster(client, db):
    from models import Batch, BatchCoder, BatchStatus, Specialty
    b = Batch(name="PL", specialty=Specialty.IP_DRG, status=BatchStatus.OPEN, created_by="t",
              charts_per_coder=1, is_direct_assignment=False, use_weighted=True, use_dpo=False,
              force_closed=False)
    db.add(b); db.flush()
    db.add_all([BatchCoder(batch_id=b.id, coder_name="Asha", emp_id="E77"),
                BatchCoder(batch_id=b.id, coder_name="Bo", emp_id="E78")])
    db.commit()
    db.execute(text("INSERT INTO practice_sessions (batch_id, coder_name, specialty, token, chart_ids, status) "
                    "VALUES (:b,'Asha','IP-DRG','PRC-ASHA0001','[]','pending')"), {"b": b.id})
    db.commit()
    st = _open(client, "practicelab", b.id)
    r = client.post(f"/joining/{st['link_code']}", json={"emp_id": "E77", "pin": st["pin"]})
    assert r.json()["token"] == "PRC-ASHA0001" and r.json()["path"] == "/practice/PRC-ASHA0001"
    # On the roster but no code issued yet: told so, not "not on this batch".
    r = client.post(f"/joining/{st['link_code']}", json={"emp_id": "E78", "pin": st["pin"]})
    assert r.status_code == 404 and "not been issued" in r.json()["detail"]
    # A closed batch cannot open joining.
    b.status = BatchStatus.CLOSED; db.commit()
    assert client.post(f"/joining/manage/practicelab/{b.id}/open", json={}).status_code == 400
