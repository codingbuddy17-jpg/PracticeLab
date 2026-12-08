"""
Adding someone late, in Auditor and Assessment (PracticeLab already could).
Nobody else's code or paper changes; the newcomer sits the CURRENT cycle /
the same assessment, and the batch log records it.
"""
from collections import Counter

from conftest import seed_question_pool
from models import (AuditAllocationCycle, AuditAssignment, AuditSession, GeneratedAssessmentStudent,
                    SessionEvent)
from test_practice_submission_phase3a import _audit_batch, _audit_chart


# ── Auditor ─────────────────────────────────────────────────────────────────

def test_a_late_auditor_joins_the_current_cycle(client, db):
    charts = [_audit_chart(db, 80 + i) for i in range(3)]
    opened = _audit_batch(client, [c.id for c in charts], clean_share=0)
    bid = opened["batch_id"]
    before = {s.id: s.token for s in db.query(AuditSession).filter_by(batch_id=bid)}

    out = client.post(f"/auditor/batches/{bid}/auditors", json={
        "auditors": [{"name": "Late Larry", "emp_id": "AUD-9"},
                     {"name": "Auditor One", "emp_id": "AUD-1"}],   # already on roster
        "added_by": "Tess"}).json()
    assert [a["name"] for a in out["added"]] == ["Late Larry"]
    assert out["skipped_duplicates"] == ["Auditor One"]
    assert out["allocated"] and out["access_codes"][0]["auditor_name"] == "Late Larry"

    # Same cycle, not a new one; nobody else's code moved.
    assert db.query(AuditAllocationCycle).filter_by(batch_id=bid).count() == 1
    db.expire_all()
    after = {s.id: s.token for s in db.query(AuditSession).filter_by(batch_id=bid)}
    assert all(after[k] == v for k, v in before.items()) and len(after) == len(before) + 1
    larry = db.query(AuditSession).filter_by(batch_id=bid, auditor_name="Late Larry").one()
    assert larry.cycle_id == db.query(AuditAllocationCycle).filter_by(batch_id=bid).one().id
    assert db.query(AuditAssignment).filter_by(batch_id=bid, auditor_name="Late Larry").count() == 3

    # Asking again does not issue a second code in the same cycle.
    again = client.post(f"/auditor/batches/{bid}/run-allocation",
                        json={"run_by": "Tess", "late_auditors": ["AUD-9"]})
    assert again.status_code == 400
    ev = db.query(SessionEvent).filter_by(module="auditor", batch_id=bid, action="add").all()
    assert [(e.person, e.actor) for e in ev] == [("Late Larry", "Tess")]


def test_a_late_auditor_gets_the_version_everyone_in_the_cycle_got(client, db):
    """
    Rotation serves versions[uses mod count] by the chart's cycle count. Joining
    the current cycle late must see the count everyone in it saw — counting the
    cycle itself would hand the newcomer the NEXT version.
    """
    from models import AuditKeySet
    chart = _audit_chart(db, 90)
    for code in ("I10", "E11.9"):   # each must be on the key: "Add" = the claim dropped it
        db.add(AuditKeySet(chart_id=chart.id, name=f"Missed {code}", authored_by="QA",
                           mutations=[{"section": "SDx", "action": "Add", "correct_value": code}]))
    db.commit()
    opened = _audit_batch(client, [chart.id], clean_share=0)
    bid = opened["batch_id"]
    client.post(f"/auditor/batches/{bid}/auditors", json={
        "auditors": [{"name": "Late Lou", "emp_id": "AUD-8"}], "added_by": "Tess"})
    rows = db.query(AuditAssignment).filter_by(batch_id=bid).all()
    assert len(rows) == 2 and rows[0].set_id is not None
    assert rows[0].set_id == rows[1].set_id


def test_no_late_add_to_a_closed_batch(client, db):
    charts = [_audit_chart(db, 95)]
    opened = _audit_batch(client, [c.id for c in charts], clean_share=0)
    from models import AuditBatch, BatchStatus
    b = db.query(AuditBatch).get(opened["batch_id"]); b.status = BatchStatus.CLOSED; db.commit()
    r = client.post(f"/auditor/batches/{b.id}/auditors", json={"auditors": [{"name": "X"}]})
    assert r.status_code == 400


# ── Assessment ──────────────────────────────────────────────────────────────

def _gen(client, db, randomise=True):
    seed_question_pool(db)
    return client.post("/assessment/generate", json={
        "assessment_name": "Late", "batch_name": "W1",
        "coders": [{"coder_name": n, "employee_id": e} for n, e in (("Ann", "E1"), ("Ben", "E2"))],
        "duration_minutes": 45, "total_questions": 6,
        "specialty_mix": [{"specialty": "IP-DRG", "pct": 1.0, "topic_filter": ""}],
        "difficulty_mode": "auto", "generated_by": "t", "save_config": False,
        "randomise": randomise,
    }).json()


def test_a_late_candidate_gets_a_paper_from_this_assessments_questions(client, db):
    gen = _gen(client, db)
    aid = gen["assessment_id"]
    papers = [s.questions_json for s in db.query(GeneratedAssessmentStudent).filter_by(assessment_id=aid)]
    issued = {q["question_id"] for p in papers for q in p}
    before = {s["coder_name"]: s["session_token"] for s in gen["sessions"]}

    out = client.post(f"/assessment/{aid}/sessions/add", json={
        "coders": [{"coder_name": "Cat", "employee_id": "E3"},
                   {"coder_name": "ann", "employee_id": "E1"}],   # same person as Ann
        "added_by": "Tess"}).json()
    assert [a["coder_name"] for a in out["added"]] == ["Cat"]
    assert out["skipped_duplicates"] == ["ann"]
    assert out["duration_minutes"] == 45 and out["added"][0]["questions"] == 6

    rows = client.get(f"/assessment/{aid}/sessions").json()["sessions"]
    assert {r["coder_name"]: r["session_token"] for r in rows if r["coder_name"] != "Cat"} == before
    cat_tok = out["added"][0]["session_token"]
    start = client.post(f"/assessment/take/{cat_tok}/start", params={"device": "d"})
    assert start.status_code == 200
    qs = start.json()["questions"]
    assert len(qs) == 6 and {q["question_id"] for q in qs} <= issued
    assert all("correct_answer" not in q for q in qs)


def test_a_late_paper_keeps_a_corrected_key_and_a_void(client, db):
    """Graded the way everyone else is: a rekey or void already applied comes with it."""
    gen = _gen(client, db, randomise=False)   # every paper carries every question
    aid = gen["assessment_id"]
    papers = [s.questions_json for s in db.query(GeneratedAssessmentStudent).filter_by(assessment_id=aid)]
    q0 = papers[0][0]
    wrong = next(q0[f"option_{l}"] for l in "abcd"
                 if q0.get(f"option_{l}") and l.upper() != q0["correct_answer"])
    r = client.post(f"/assessment/{aid}/question/{q0['question_id']}/change",
                    params={"passphrase": "test-passphrase"},
                    json={"action": "rekey", "reason": "Key was wrong", "trainer_name": "T",
                          "correct_text": wrong})
    assert r.status_code == 200, r.text
    q1 = papers[0][1]
    client.post(f"/assessment/{aid}/question/{q1['question_id']}/change",
                params={"passphrase": "test-passphrase"},
                json={"action": "void", "reason": "Ambiguous", "trainer_name": "T"})

    out = client.post(f"/assessment/{aid}/sessions/add",
                      json={"coders": [{"coder_name": "Cat"}]}).json()
    db.expire_all()
    slot = db.query(GeneratedAssessmentStudent).filter_by(
        assessment_id=aid, student_label="Cat").one()
    mine = {q["question_id"]: q for q in slot.questions_json}
    k = mine[q0["question_id"]]
    assert k[f"option_{k['correct_answer'].lower()}"] == wrong
    assert k[f"option_{k['original_correct_answer'].lower()}"] == q0[f"option_{q0['correct_answer'].lower()}"]
    assert mine[q1["question_id"]].get("voided")


def test_late_papers_are_not_a_copy_of_one_colleagues(client, db):
    gen = _gen(client, db)
    aid = gen["assessment_id"]
    out = client.post(f"/assessment/{aid}/sessions/add", json={
        "coders": [{"coder_name": f"L{i}"} for i in range(20)]}).json()
    assert len(out["added"]) == 20
    db.expire_all()
    orders = Counter(tuple(q["question_id"] for q in s.questions_json) for s in
                     db.query(GeneratedAssessmentStudent).filter(
                         GeneratedAssessmentStudent.assessment_id == aid,
                         GeneratedAssessmentStudent.student_label.like("L%")))
    assert len(orders) > 1
