"""
The batch TNI: RAG 85/75, judged only on enough evidence, with the why (the
wrong answer chosen, the question type), the action (group, 1:1, or check the
questions), a per-coder list and progress across the batch's papers.

Each coder answers by option TEXT, because options are shuffled per coder.
"""
import json

from conftest import make_chart, make_question

from models import AssessmentSession, GeneratedAssessmentStudent


def _gen(client, name, n_coders, n_questions, batch="B1", prefix="C"):
    coders = [{"coder_name": f"{prefix}{i}", "employee_id": f"E{i}"} for i in range(n_coders)]
    r = client.post("/assessment/generate", json={
        "assessment_name": name, "coders": coders, "duration_minutes": 60,
        "total_questions": n_questions,
        "specialty_mix": [{"specialty": "IP-DRG", "pct": 1.0, "topic_filter": ""}],
        "difficulty_mode": "auto", "generated_by": "trainer", "save_config": False,
        "randomise": True, "batch_name": batch,
    })
    assert r.status_code == 200, r.text
    return r.json()["sessions"]


def _sit(client, token, pick):
    """pick(question_text) -> the option TEXT to choose."""
    started = client.post(f"/assessment/take/{token}/start").json()
    for i, q in enumerate(started["questions"]):
        want = pick(q["question_text"])
        letter = next(l for l in "ABCD" if q[f"option_{l.lower()}"] == want)
        client.post(f"/assessment/take/{token}/answer", json={
            "question_index": i, "question_id": q["question_id"], "selected_answer": letter})
    assert client.post(f"/assessment/take/{token}/submit",
                       json={"auto_submitted": False}).status_code == 200


def _drill(client, batch="B1"):
    r = client.get("/assessment/analytics/batch-drill", params={"batch_name": batch})
    assert r.status_code == 200, r.text
    return r.json()


def _topic(d, name):
    return next(t for t in d["tni"]["topics"] if t["topic"].casefold() == name.casefold())


def test_spelling_variants_are_one_topic_everywhere(client, db):
    make_question(db, topic="Sepsis", text="Q1")
    make_question(db, topic="sepsis  ", text="Q2")
    db.commit()
    for s in _gen(client, "P1", 3, 2):
        _sit(client, s["session_token"], lambda t: "Option A")
    d = _drill(client)
    assert [t["topic"] for t in d["tni"]["topics"]] == ["Sepsis"] or \
        [t["topic"] for t in d["tni"]["topics"]] == ["sepsis"]
    assert len(d["all_topics"]) == 1, d["all_topics"]
    by_topic = client.get("/assessment/analytics/by-topic").json()["topics"]
    assert len(by_topic) == 1, by_topic


def test_a_thin_topic_is_still_banded_but_tagged_limited(client, db):
    """A small batch still gets a band on every topic it answered; thin evidence
    is a tag and a re-check, never a group session or named 1:1s."""
    make_question(db, topic="Sepsis", text="Q1")
    db.commit()
    for s in _gen(client, "P1", 6, 1):
        _sit(client, s["session_token"], lambda t: "Option B")
    d = _drill(client)
    t = _topic(d, "Sepsis")
    assert t["accuracy_pct"] == 0.0
    assert t["band"] == "red" and t["limited"] is True
    assert t["limited_text"] == "6 answers, 1 question"
    assert t["gap"] == "recheck" and t["gap_text"] == "Re-check on the next paper"
    assert t["insights"][0].startswith("Limited data: 6 answers, 1 question")
    assert not any("whole group" in x or "1:1" in x for x in t["insights"])
    assert d["tni"]["summary"]["red"] == 1 and d["tni"]["summary"]["limited"] == 1
    assert "low_evidence" not in d["tni"]["summary"]
    weak = [w["topic"] for w in d["weak_topics"]]
    assert weak == ["Sepsis"] and d["weak_topics"][0]["limited"] is True


def test_enough_evidence_is_not_tagged_limited(client, db):
    make_question(db, topic="Sepsis", text="Q1")
    make_question(db, topic="Sepsis", text="Q2")
    db.commit()
    for s in _gen(client, "P1", 3, 2):
        _sit(client, s["session_token"], lambda t: "Option A")
    t = _topic(_drill(client), "Sepsis")
    assert t["band"] == "green" and t["limited"] is False and t["limited_text"] is None


def test_group_gap_with_the_wrong_answer_named(client, db):
    """10 coders, 2 questions; 4 right on both, 6 wrong — spread so nothing is misleading."""
    make_question(db, topic="Sepsis", text="Q1")
    make_question(db, topic="Sepsis", text="Q2")
    db.commit()
    sessions = _gen(client, "P1", 10, 2)
    wrong = ["Option B", "Option B", "Option C", "Option C", "Option D", "Option D"]
    for i, s in enumerate(sessions):
        _sit(client, s["session_token"], lambda t, i=i: "Option A" if i < 4 else wrong[i - 4])
    d = _drill(client)
    t = _topic(d, "Sepsis")
    assert t["accuracy_pct"] == 40.0 and t["band"] == "red"
    assert t["suspect_questions"] == []
    assert t["gap"] == "group"
    assert len(t["weak_coders"]) == 6
    top = t["missed_questions"][0]["top_wrong"]
    assert top["count"] == 2 and top["text"] in ("Option B", "Option C", "Option D")
    assert any("whole group" in s for s in t["insights"])
    assert [w["topic"] for w in d["weak_topics"]] == [t["topic"]]


def test_few_weak_coders_means_one_to_one(client, db):
    make_question(db, topic="Sepsis", text="Q1")
    make_question(db, topic="Sepsis", text="Q2")
    db.commit()
    sessions = _gen(client, "P1", 10, 2)
    for i, s in enumerate(sessions):
        _sit(client, s["session_token"], lambda t, i=i: "Option B" if i >= 8 else "Option A")
    t = _topic(_drill(client), "Sepsis")
    assert t["accuracy_pct"] == 80.0 and t["band"] == "amber"
    assert t["gap"] == "individual"
    assert sorted(w["coder_name"] for w in t["weak_coders"]) == ["C8", "C9"]


def test_a_misleading_question_points_at_the_question_not_the_people(client, db):
    make_question(db, topic="Sepsis", text="Q1")
    make_question(db, topic="Sepsis", text="Q2")
    db.commit()
    sessions = _gen(client, "P1", 10, 2)
    # Q1: 7 of 10 take the same bait. Q2: everyone right.
    for i, s in enumerate(sessions):
        _sit(client, s["session_token"],
             lambda t, i=i: "Option C" if (t == "Q1" and i >= 3) else "Option A")
    t = _topic(_drill(client), "Sepsis")
    assert t["band"] == "red", t   # 13/20 = 65%
    assert [q["question_text"] for q in t["suspect_questions"]] == ["Q1"]
    assert "misleading" in t["suspect_questions"][0]["flags"]
    assert t["gap"] == "check_questions"
    assert any("Check them before teaching" in s for s in t["insights"])


def test_knows_the_rule_cannot_apply_it(client, db):
    qs = [make_question(db, topic="Sepsis", text=f"C{i}") for i in range(2)] + \
         [make_question(db, topic="Sepsis", text=f"S{i}") for i in range(2)]
    for q in qs[:2]:
        q.question_type = "Conceptual"
    for q in qs[2:]:
        q.question_type = "Scenario"
    db.commit()
    # Scenario: two coders right, two wrong on different options — hard, not misleading.
    miss = {2: "Option B", 3: "Option C"}
    for i, s in enumerate(_gen(client, "P1", 4, 4)):
        _sit(client, s["session_token"],
             lambda t, i=i: "Option A" if t.startswith("C") or i not in miss else miss[i])
    t = _topic(_drill(client), "Sepsis")
    assert t["suspect_questions"] == []
    assert t["by_type"]["Conceptual"]["accuracy_pct"] == 100.0
    assert t["by_type"]["Scenario"]["accuracy_pct"] == 50.0
    assert any("know the rule but cannot apply it" in s for s in t["insights"]), t["insights"]


def test_action_list_names_each_coders_misses_and_progress_is_by_paper(client, db):
    make_question(db, topic="Sepsis", text="Q1")
    make_question(db, topic="Sepsis", text="Q2")
    db.commit()
    # Paper 1: everyone wrong on both. Paper 2: everyone right.
    for s in _gen(client, "P1", 4, 2):
        _sit(client, s["session_token"], lambda t: "Option B")
    for s in _gen(client, "P2", 4, 2):
        _sit(client, s["session_token"], lambda t: "Option A")
    d = _drill(client)
    t = _topic(d, "Sepsis")
    assert [p["accuracy_pct"] for p in t["progress"]] == [0.0, 100.0]
    assert t["progress"][1]["change"] == 100.0
    assert any("Improved 100.0 points" in s for s in t["insights"])

    acts = {a["coder_name"]: a for a in d["tni"]["coder_actions"]}
    a = acts["C0"]["topics"][0]
    assert a["topic"] == t["topic"] and a["accuracy_pct"] == 50.0
    assert a["first_pct"] == 0.0 and a["latest_pct"] == 100.0
    assert {m["chose"] for m in a["missed"]} == {"Option B"}
    assert len(a["missed"]) == 2
    qs = d["tni"]["questions"]
    assert {qs[m["ref"]]["key_text"] for m in a["missed"]} == {"Option A"}
    assert {qs[m["ref"]]["question_text"] for m in a["missed"]} == {"Q1", "Q2"}


def test_chart_library_matches_like_the_allocator(client, db):
    make_chart(db, category="Sepsis, Renal")
    make_chart(db, category="Renal")
    make_question(db, topic="Sepsis", text="Q1")
    make_question(db, topic="Sepsis", text="Q2")
    db.commit()
    for s in _gen(client, "P1", 6, 2):
        _sit(client, s["session_token"], lambda t: "Option B")
    t = _topic(_drill(client), "Sepsis")
    assert t["chart_matches"]["total"] == 1


def test_a_voided_question_is_left_out(client, db):
    make_question(db, topic="Sepsis", text="Q1")
    make_question(db, topic="Sepsis", text="Q2")
    db.commit()
    sessions = _gen(client, "P1", 6, 2)
    for s in sessions:
        _sit(client, s["session_token"], lambda t: "Option A" if t == "Q2" else "Option B")
    # Void Q1 on every paper, the way the re-key service marks it.
    for slot in db.query(GeneratedAssessmentStudent).all():
        qs = json.loads(slot.questions_json) if isinstance(slot.questions_json, str) else slot.questions_json
        for q in qs:
            if q["question_text"] == "Q1":
                q["voided"] = {"by": "t", "reason": "bad"}
        slot.questions_json = json.dumps(qs)
    db.commit()
    t = _topic(_drill(client), "Sepsis")
    assert t["total"] == 6 and t["accuracy_pct"] == 100.0


def test_tni_workbook_has_one_row_per_thing(client, db):
    import io
    from openpyxl import load_workbook
    make_question(db, topic="Sepsis", text="Q1")
    make_question(db, topic="Sepsis", text="Q2")
    db.commit()
    for s in _gen(client, "P1", 4, 2):
        _sit(client, s["session_token"], lambda t: "Option B")
    for s in _gen(client, "P2", 4, 2):
        _sit(client, s["session_token"], lambda t: "Option A")
    r = client.get("/assessment/analytics/batch-tni.xlsx", params={"batch_name": "B1"})
    assert r.status_code == 200, r.text
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == ["Topics", "Questions", "Coder Actions", "Coder Misses",
                             "Weak Coders by Topic", "Progress"]
    rows = lambda ws: [r for r in ws.iter_rows(min_row=4, values_only=True) if any(v is not None for v in r)]
    assert [r[0] for r in rows(wb["Topics"])] == ["Sepsis"]
    assert len(rows(wb["Questions"])) == 2
    assert len(rows(wb["Coder Actions"])) == 4          # 4 coders x 1 topic
    assert len(rows(wb["Coder Misses"])) == 8           # each missed both on paper 1 (2 questions x 4)
    assert {r[5] for r in rows(wb["Coder Misses"])} == {"Option B"}
    prog = rows(wb["Progress"])
    assert prog[0][2] == 0.0 and prog[0][5] == 100.0 and prog[0][7] == 100.0
    # No cell holds one name per line.
    for ws in wb.worksheets:
        for row in ws.iter_rows(min_row=4, values_only=True):
            assert not any(isinstance(v, str) and v.count("\n") > 2 for v in row)


def test_batch_pdf_carries_the_tni(client, db):
    from services.pdf_report_service import _batch_tni_section
    make_question(db, topic="Sepsis", text="Q1")
    make_question(db, topic="Sepsis", text="Q2")
    db.commit()
    for s in _gen(client, "P1", 6, 2):
        _sit(client, s["session_token"], lambda t: "Option B")
    r = client.get("/assessment/analytics/batch-report.pdf", params={"batch_name": "B1"})
    assert r.status_code == 200 and r.content[:4] == b"%PDF"

    # The section itself, read off the flowables (no PDF text reader in this project).
    els = []
    _batch_tni_section(els, _drill(client)["tni"])

    def texts(x):
        if hasattr(x, "text"):
            yield x.text
        for row in getattr(x, "_cellvalues", []) or []:
            for cell in row:
                yield from texts(cell)

    text = " ".join(t for e in els for t in texts(e))
    assert "green 85%+" in text
    assert "Most-missed question" in text
    assert "Q1" in text and "Option B" in text


def _t(**kw):
    base = {"enough_evidence": True, "band": "red", "total": 40, "questions": 4, "suspect_questions": [],
            "missed_questions": [], "by_type": {}, "by_difficulty": {}, "gap": "group",
            "weak_coders": [1] * 6, "coders_in_topic": 10, "progress": []}
    base.update(kw)
    return base


def test_a_split_is_not_offered_when_the_questions_are_in_doubt():
    from services.assessment_tni import _insights
    split = {"Conceptual": {"correct": 10, "total": 10, "accuracy_pct": 100.0},
             "Scenario": {"correct": 2, "total": 10, "accuracy_pct": 20.0}}
    assert any("cannot apply" in s for s in _insights(_t(by_type=split)))
    assert not any("cannot apply" in s for s in _insights(_t(by_type=split, gap="check_questions")))


def test_hard_only_is_said_only_when_medium_is_fine():
    from services.assessment_tni import _insights
    d = lambda m: {"Easy": {"correct": 10, "total": 10, "accuracy_pct": 100.0},
                   "Medium": {"correct": m, "total": 10, "accuracy_pct": m * 10.0},
                   "Hard": {"correct": 3, "total": 10, "accuracy_pct": 30.0}}
    assert any("Only the Hard" in s for s in _insights(_t(by_difficulty=d(9))))
    assert not any("Only the Hard" in s for s in _insights(_t(by_difficulty=d(5))))


def test_a_question_missed_on_two_papers_is_one_miss_twice(client, db):
    make_question(db, topic="Sepsis", text="Q1")
    make_question(db, topic="Sepsis", text="Q2")
    db.commit()
    for paper, pick in (("P1", "Option B"), ("P2", "Option C")):
        for s in _gen(client, paper, 4, 2):
            _sit(client, s["session_token"], lambda t, pick=pick: pick if t == "Q1" else "Option A")
    a = next(x for x in _drill(client)["tni"]["coder_actions"] if x["coder_name"] == "C0")
    missed = a["topics"][0]["missed"]
    assert len(missed) == 1 and missed[0]["times"] == 2
    assert missed[0]["chose"] == "Option B / Option C"


def test_a_small_batch_reads_as_limited_in_the_grid_the_pdf_and_the_workbook(client, db):
    """Two coders, one question a paper: every number is shown and banded, and
    every place says the data is limited instead of withholding the band."""
    import io
    from openpyxl import load_workbook
    from services.pdf_report_service import _batch_tni_section
    make_question(db, topic="Sepsis", text="Q1")
    db.commit()
    for s in _gen(client, "P1", 2, 1):
        _sit(client, s["session_token"], lambda t: "Option B")
    for s in _gen(client, "P2", 2, 1):
        _sit(client, s["session_token"], lambda t: "Option A")
    d = _drill(client)
    t = _topic(d, "Sepsis")
    assert t["band"] == "red"            # 2 of 4 overall
    assert t["limited"] and t["gap"] == "recheck"
    cells = t["progress"]
    assert [c["band"] for c in cells] == ["red", "green"]
    assert all(c["limited"] for c in cells)
    assert all(c["change"] is None for c in cells), "a change was measured off two answers"
    assert not any("Improved" in x or "Fell" in x for x in t["insights"])

    els = []
    _batch_tni_section(els, d["tni"])

    def texts(x):
        if hasattr(x, "text"):
            yield x.text
        for row in getattr(x, "_cellvalues", []) or []:
            for cell in row:
                yield from texts(cell)
    text = " ".join(x for e in els for x in texts(e))
    assert "Limited data" in text and "Re-check on the next paper" in text
    assert "enough evidence" not in text.lower()

    wb = load_workbook(io.BytesIO(
        client.get("/assessment/analytics/batch-tni.xlsx", params={"batch_name": "B1"}).content))
    head = [c.value for c in wb["Topics"][3]]
    row = [c.value for c in wb["Topics"][4]]
    assert row[head.index("Evidence")] == "Limited data"
    assert row[head.index("Action")] == "Re-check on the next paper"
    assert row[head.index("Band")] == "Red"
