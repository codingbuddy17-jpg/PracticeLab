"""
Who got each question right or wrong, and correcting a question's key after
the paper was sat (CR-005-Dec).

Every coder's paper is frozen with its own option order, so these tests sit
real papers and pick answers BY TEXT, the same way the feature works. The pool
is the whole paper (12 of 12), so every coder carries every question and the
cases are forced rather than left to the random draw.
"""
import io
import json

from openpyxl import load_workbook

from conftest import seed_question_pool
from xlsx_layout import load_content

from models import (
    AssessmentAuditLog, AssessmentQuestion, AssessmentResponse, AssessmentResult,
    AssessmentSession, GeneratedAssessmentStudent,
)

AUTH = {"passphrase": "test-passphrase"}
TARGET = "IP-DRG-E0"


def _paper(db, sess):
    slot = db.query(GeneratedAssessmentStudent).filter(
        GeneratedAssessmentStudent.id == sess.student_slot_id).first()
    qs = slot.questions_json
    return json.loads(qs) if isinstance(qs, str) else qs


def _letter(q, text):
    return next(l for l in "ABCD" if q[f"option_{l.lower()}"] == text)


def _sit_three(client, db, threshold=90, submit=(True, True, True)):
    """
    Three coders sit all 12 questions correctly, except on TARGET:
    Ann picks Option A (the key), Ben picks Option B, Cal leaves it blank.
    """
    seed_question_pool(db)
    gen = client.post("/assessment/generate", json={
        "assessment_name": "Rekey", "batch_name": "W1",
        "coders": [{"coder_name": n, "employee_id": e}
                   for n, e in (("Ann", "E1"), ("Ben", "E2"), ("Cal", "E3"))],
        "duration_minutes": 30, "total_questions": 12,
        "specialty_mix": [{"specialty": "IP-DRG", "pct": 1.0, "topic_filter": ""}],
        "difficulty_mode": "auto", "generated_by": "t", "save_config": False,
        "randomise": True, "pass_threshold": threshold,
    }).json()
    aid = gen["assessment_id"]
    tokens = {s["coder_name"]: s["session_token"] for s in gen["sessions"]}
    picks = {"Ann": "Option A", "Ben": "Option B", "Cal": None}
    for (name, token), do_submit in zip(tokens.items(), submit):
        client.post(f"/assessment/take/{token}/start")
        sess = db.query(AssessmentSession).filter(AssessmentSession.session_token == token).first()
        for i, q in enumerate(_paper(db, sess)):
            if q["question_id"] == TARGET:
                if picks[name] is None:
                    continue
                pick = _letter(q, picks[name])
            else:
                pick = q["correct_answer"]
            client.post(f"/assessment/take/{token}/answer", json={
                "question_index": i, "question_id": q["question_id"], "selected_answer": pick})
        if do_submit:
            client.post(f"/assessment/take/{token}/submit", json={"auto_submitted": False})
    return aid, tokens


def _score(db, token):
    sess = db.query(AssessmentSession).filter(AssessmentSession.session_token == token).first()
    return db.query(AssessmentResult).filter(AssessmentResult.session_id == sess.id).first()


def _change(client, aid, **body):
    body = {"reason": "Key was wrong per OCG", "trainer_name": "Tess", **body}
    return client.post(f"/assessment/{aid}/question/{TARGET}/change", params=AUTH, json=body)


def _target(client, aid):
    rows = client.get(f"/assessment/{aid}/question-summary", params=AUTH).json()["questions"]
    return next(r for r in rows if r["question_id"] == TARGET)


# ── 1. Who got each question right or wrong ──────────────────────────────────

def test_summary_names_each_outcome_and_what_the_wrong_ones_chose(client, db):
    aid, _ = _sit_three(client, db)
    t = _target(client, aid)
    assert [p["coder_name"] for p in t["correct_by"]] == ["Ann"]
    assert [(p["coder_name"], p["chose"]) for p in t["wrong_by"]] == [("Ben", "Option B")]
    assert [p["coder_name"] for p in t["skipped_by"]] == ["Cal"]
    assert t["correct_text"] == "Option A"
    assert (t["correct"], t["total"], t["accuracy_pct"]) == (1, 2, 50.0)
    # Tallied by TEXT even though each coder saw a different letter order.
    tally = {o["text"]: o["count"] for o in t["options"]}
    assert tally["Option A"] == 1 and tally["Option B"] == 1


def test_summary_is_open_to_view_without_the_passphrase(client, db):
    """The user's decision: who answered what is a trainer view, not a secret."""
    aid, _ = _sit_three(client, db)
    assert client.get(f"/assessment/{aid}/question-summary").status_code == 200


def test_responses_export_has_question_sheets_with_names(client, db):
    aid, _ = _sit_three(client, db)
    wb = load_content(client.get(f"/assessment/{aid}/export-responses.xlsx").content)
    assert {"Responses", "Question Summary", "Answers by Person"} <= set(wb.sheetnames)
    ws = wb["Question Summary"]
    head = [c.value for c in ws[1]]
    row = next(r for r in ws.iter_rows(min_row=2, values_only=True) if r[0] == TARGET)
    rec = dict(zip(head, row))
    assert rec["Answered correctly"] == "Ann (E1)"
    # Names sit on one unwrapped line, so a big batch cannot make the row tall.
    names_cell = next(c for c in ws[1] if c.value == "Answered correctly").column
    assert not ws.cell(row=2, column=names_cell).alignment.wrap_text
    assert rec["Answered wrong (and what they chose)"] == "Ben (E2) chose: Option B"
    assert rec["Not answered (who)"] == "Cal (E3)"
    people = wb["Answers by Person"]
    head = [c.value for c in people[1]]
    ben = [dict(zip(head, r)) for r in people.iter_rows(min_row=2, values_only=True)
           if r[0] == "Ben" and r[2] == TARGET]
    assert ben and ben[0]["Result"] == "Wrong" and ben[0]["Their answer"] == "Option B"


def test_responses_row_colour_uses_the_papers_own_pass_mark(client, db):
    """Ben's 11 of 12 is 91.7%: green under the old fixed 80, a FAIL at this paper's 95."""
    aid, _ = _sit_three(client, db, threshold=95)
    ws = load_workbook(io.BytesIO(client.get(f"/assessment/{aid}/export-responses.xlsx").content))["Responses"]
    ben = next(r for r in ws.iter_rows(min_row=2) if r[0].value == "Ben")   # 11 of 12
    assert ben[0].fill.fgColor.rgb.endswith("FEE2E2")   # fail fill, not the old fixed-80 green


# ── 2. Correcting the key ─────────────────────────────────────────────────────

def test_rekey_regrades_every_submitted_paper_and_reports_pass_fail_moves(client, db):
    aid, tokens = _sit_three(client, db, threshold=90)
    before = {n: _score(db, t).score_pct for n, t in tokens.items()}
    assert before["Ann"] == 100.0 and before["Ben"] < 100.0

    out = _change(client, aid, action="rekey", correct_text="Option B")
    assert out.status_code == 200, out.text
    body = out.json()
    assert body["old_key"] == "Option A" and body["new_key"] == "Option B"
    assert body["answers_now_correct"] == 1 and body["answers_now_wrong"] == 1
    db.expire_all()
    after = {n: _score(db, t).score_pct for n, t in tokens.items()}
    assert after["Ann"] == before["Ben"] and after["Ben"] == before["Ann"]
    assert after["Cal"] == before["Cal"]                 # blank stays blank
    # Every paper now carries B's letter as its key, with a history.
    for t in tokens.values():
        sess = db.query(AssessmentSession).filter(AssessmentSession.session_token == t).first()
        q = next(q for q in _paper(db, sess) if q["question_id"] == TARGET)
        assert q[f"option_{q['correct_answer'].lower()}"] == "Option B"
        assert q["rekey_history"][0]["from"] == "Option A"
    log = db.query(AssessmentAuditLog).filter(AssessmentAuditLog.action == "question-rekey").one()
    assert "Key was wrong per OCG" in log.details and log.trainer_name == "Tess"


def test_rekey_leaves_a_trainers_own_correction_standing(client, db):
    aid, tokens = _sit_three(client, db)
    ben = db.query(AssessmentSession).filter(AssessmentSession.session_token == tokens["Ben"]).first()
    idx = next(i for i, q in enumerate(_paper(db, ben)) if q["question_id"] == TARGET)
    client.post(f"/assessment/{aid}/session/{ben.id}/response/{idx}/override", params=AUTH,
                json={"is_correct": False, "reason": "Discussed: guessed", "trainer_name": "Tess"})
    _change(client, aid, action="rekey", correct_text="Option B")
    db.expire_all()
    t = _target(client, aid)
    assert "Ben" in [p["coder_name"] for p in t["wrong_by"]]


def test_a_coder_still_sitting_is_graded_against_the_new_key_and_never_sees_it(client, db):
    aid, tokens = _sit_three(client, db, submit=(True, False, True))
    _change(client, aid, action="rekey", correct_text="Option B")
    # Resuming re-serves the paper: it must carry no trace of the key.
    served = client.post(f"/assessment/take/{tokens['Ben']}/start")
    assert served.status_code == 200
    q = next(q for q in served.json()["questions"] if q["question_id"] == TARGET)
    assert not {"correct_answer", "rekey_history", "original_correct_answer"} & set(q)
    client.post(f"/assessment/take/{tokens['Ben']}/submit", json={"auto_submitted": False})
    db.expire_all()
    assert _score(db, tokens["Ben"]).score_pct == 100.0


def test_rekey_to_an_option_that_does_not_exist_is_refused(client, db):
    aid, _ = _sit_three(client, db)
    assert _change(client, aid, action="rekey", correct_text="Option Z").status_code == 400
    assert _change(client, aid, action="rekey", correct_text="Option A").status_code == 400


def test_change_needs_the_passphrase_and_a_reason(client, db):
    aid, _ = _sit_three(client, db)
    r = client.post(f"/assessment/{aid}/question/{TARGET}/change",
                    json={"action": "void", "reason": "broken", "trainer_name": "T"})
    assert r.status_code == 403
    assert _change(client, aid, action="void", reason="no").status_code == 400


def test_bank_is_corrected_only_when_asked(client, db):
    aid, _ = _sit_three(client, db)
    _change(client, aid, action="rekey", correct_text="Option B")
    bank = db.query(AssessmentQuestion).filter(AssessmentQuestion.question_id == TARGET).one()
    assert bank.correct_answer == "A"
    _change(client, aid, action="rekey", correct_text="Option C", update_bank=True)
    db.expire_all()
    assert db.query(AssessmentQuestion).filter(AssessmentQuestion.question_id == TARGET).one().correct_answer == "C"


# ── Voiding ───────────────────────────────────────────────────────────────────

def test_void_drops_the_question_from_every_score_and_figure(client, db):
    aid, tokens = _sit_three(client, db)
    assert _change(client, aid, action="void").status_code == 200
    db.expire_all()
    for name in ("Ann", "Ben", "Cal"):
        res = _score(db, tokens[name])
        assert res.total_questions == 11
        assert res.correct_count == 11 and res.score_pct == 100.0
    t = _target(client, aid)
    assert t["voided"] and t["total"] == 0 and not t["wrong_by"]
    drill = client.get(f"/assessment/analytics/assessment/{aid}").json()
    row = next(q for q in drill["question_accuracy"] if q["question_id"] == TARGET)
    assert row["voided"] and row["total"] == 0
    assert sum(tp["total"] for tp in drill["topic_breakdown"]) == 11 * 3 - 0
    # The review shows it, uncounted.
    ann = db.query(AssessmentSession).filter(AssessmentSession.session_token == tokens["Ann"]).first()
    rev = client.get(f"/assessment/{aid}/session/{ann.id}/review").json()
    vq = next(q for q in rev["questions"] if q["question_id"] == TARGET)
    assert vq["voided"] and vq["is_correct"] is False


def test_a_voided_answer_cannot_be_corrected_one_coder_at_a_time(client, db):
    aid, tokens = _sit_three(client, db)
    _change(client, aid, action="void")
    ben = db.query(AssessmentSession).filter(AssessmentSession.session_token == tokens["Ben"]).first()
    idx = next(i for i, q in enumerate(_paper(db, ben)) if q["question_id"] == TARGET)
    r = client.post(f"/assessment/{aid}/session/{ben.id}/response/{idx}/override", params=AUTH,
                    json={"is_correct": True, "reason": "Should count", "trainer_name": "Tess"})
    assert r.status_code == 400


def test_unvoid_restores_the_paper_exactly(client, db):
    aid, tokens = _sit_three(client, db)
    before = {n: (_score(db, t).correct_count, _score(db, t).total_questions) for n, t in tokens.items()}
    _change(client, aid, action="void")
    _change(client, aid, action="unvoid")
    db.expire_all()
    after = {n: (_score(db, t).correct_count, _score(db, t).total_questions) for n, t in tokens.items()}
    assert after == before
    assert db.query(AssessmentResponse).filter(AssessmentResponse.voided.is_(True)).count() == 0


# ── Scale ─────────────────────────────────────────────────────────────────────

def _sit_many(client, db, n):
    seed_question_pool(db)
    gen = client.post("/assessment/generate", json={
        "assessment_name": "Scale", "batch_name": "W1",
        "coders": [{"coder_name": f"Coder {i:03}", "employee_id": f"E{i:03}"} for i in range(n)],
        "duration_minutes": 30, "total_questions": 12,
        "specialty_mix": [{"specialty": "IP-DRG", "pct": 1.0, "topic_filter": ""}],
        "difficulty_mode": "auto", "generated_by": "t", "save_config": False, "randomise": True,
    }).json()
    for s in gen["sessions"]:
        t = s["session_token"]
        client.post(f"/assessment/take/{t}/start")
        sess = db.query(AssessmentSession).filter(AssessmentSession.session_token == t).first()
        for i, q in enumerate(_paper(db, sess)):
            client.post(f"/assessment/take/{t}/answer", json={
                "question_index": i, "question_id": q["question_id"], "selected_answer": q["correct_answer"]})
        client.post(f"/assessment/take/{t}/submit", json={"auto_submitted": False})
    return gen["assessment_id"]


def _statements(engine, fn):
    """(statements other than the per-paper write, per-paper write ROWS) issued by fn()."""
    from sqlalchemy import event
    seen = {"other": 0, "paper_rows": 0}

    def count(conn, cursor, statement, params, context, executemany):
        if statement.lstrip().upper().startswith("UPDATE GENERATED_ASSESSMENT_STUDENTS"):
            seen["paper_rows"] += len(params) if executemany else 1
        else:
            # Row by row: psycopg2 sends an executemany one row per round trip,
            # so counting the CALL would hide exactly the cost being guarded.
            seen["other"] += len(params) if executemany else 1
    event.listen(engine, "before_cursor_execute", count)
    try:
        fn()
    finally:
        event.remove(engine, "before_cursor_execute", count)
    return seen


def test_rekey_and_void_cost_a_fixed_number_of_statements_whatever_the_batch(client, db, engine):
    """
    A batch of 200 one coder at a time was ~800 round trips. Everything but the
    paper itself (one row per coder: each paper has its own option order) must
    be a fixed handful of statements, so 25 coders cost what 3 do.
    """
    aid = _sit_many(client, db, 25)
    rekey = _statements(engine, lambda: _change(client, aid, action="rekey", correct_text="Option B"))
    void = _statements(engine, lambda: _change(client, aid, action="void"))
    assert rekey["paper_rows"] == 25 and void["paper_rows"] == 25
    # Reads, grouped writes, the audit log and the request's own overhead.
    assert rekey["other"] <= 25, rekey
    assert void["other"] <= 25, void
    db.expire_all()
    assert all(r.score_pct == 100.0 and r.total_questions == 11
               for r in db.query(AssessmentResult).all())
