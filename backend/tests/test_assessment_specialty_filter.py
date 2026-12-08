"""
The specialty filter in Assessment analytics (user, 2026-12).

A paper carries a specialty MIX, so the filter works on answers, never on a
paper's score: with a specialty set, every accuracy counts only that
specialty's answers, only sessions whose paper carried it are in the window,
and pass rate and paper score are withheld rather than shown as if they were
about it. By Specialty is never narrowed by its own filter.

Setup: batch B1 sits a 50/50 IP-DRG + E/M paper, everyone right on IP-DRG and
wrong on E/M; batch B2 sits an E/M-only paper.
"""
import io

from conftest import make_question


def _gen(client, name, batch, mix, n_coders=4, n_questions=4, prefix="C"):
    coders = [{"coder_name": f"{prefix}{i}", "employee_id": f"{prefix}E{i}"} for i in range(n_coders)]
    r = client.post("/assessment/generate", json={
        "assessment_name": name, "coders": coders, "duration_minutes": 60,
        "total_questions": n_questions, "specialty_mix": mix,
        "difficulty_mode": "auto", "generated_by": "trainer", "save_config": False,
        "randomise": True, "batch_name": batch,
    })
    assert r.status_code == 200, r.text
    return r.json()["sessions"]


def _sit(client, token, right_if):
    started = client.post(f"/assessment/take/{token}/start").json()
    for i, q in enumerate(started["questions"]):
        want = "Option A" if right_if(q["question_text"]) else "Option B"
        letter = next(l for l in "ABCD" if q[f"option_{l.lower()}"] == want)
        client.post(f"/assessment/take/{token}/answer", json={
            "question_index": i, "question_id": q["question_id"], "selected_answer": letter})
    assert client.post(f"/assessment/take/{token}/submit",
                       json={"auto_submitted": False}).status_code == 200


def _seed(client, db):
    make_question(db, specialty="IP-DRG", topic="Sepsis", text="IP one")
    make_question(db, specialty="IP-DRG", topic="Sepsis", text="IP two")
    make_question(db, specialty="E/M", topic="MDM", text="EM one")
    make_question(db, specialty="E/M", topic="MDM", text="EM two")
    db.commit()
    mix = [{"specialty": "IP-DRG", "pct": 0.5, "topic_filter": ""},
           {"specialty": "E/M", "pct": 0.5, "topic_filter": ""}]
    for s in _gen(client, "Mixed", "B1", mix):
        _sit(client, s["session_token"], lambda t: t.startswith("IP"))
    for s in _gen(client, "EM only", "B2", [{"specialty": "E/M", "pct": 1.0, "topic_filter": ""}],
                  n_questions=2, prefix="D"):
        _sit(client, s["session_token"], lambda t: False)


def _get(client, path, **params):
    r = client.get(f"/assessment/analytics/{path}", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_overview_counts_only_that_specialty_and_withholds_whole_paper_figures(client, db):
    _seed(client, db)
    plain = _get(client, "overview")
    assert plain["overall_pass_rate"] is not None and plain["avg_score"] is not None

    ip = _get(client, "overview", specialty="IP-DRG")
    assert ip["specialty"] == "IP-DRG"
    assert ip["overall_pass_rate"] is None and ip["avg_score"] is None
    assert ip["specialty_accuracy"] == {"correct": 8, "total": 8, "accuracy_pct": 100.0}
    # Only B1's four papers carried IP-DRG.
    assert ip["total_sessions"] == 4 and ip["unique_coders_assessed"] == 4
    assert ip["top_specialties"] == []
    [bar] = ip["per_assessment_pass_rates"]
    assert bar["assessment_name"] == "Mixed" and bar["pass_rate"] is None and bar["accuracy_pct"] == 100.0

    em = _get(client, "overview", specialty="E/M")
    assert em["total_sessions"] == 8
    assert em["specialty_accuracy"]["accuracy_pct"] == 0.0
    assert {b["assessment_name"] for b in em["per_assessment_pass_rates"]} == {"Mixed", "EM only"}


def test_topic_questions_and_matrix_drop_other_specialties(client, db):
    _seed(client, db)
    topics = _get(client, "by-topic", specialty="IP-DRG")["topics"]
    assert [t["topic"] for t in topics] == ["Sepsis"] and topics[0]["total_responses"] == 8

    qs = _get(client, "question-signals", specialty="E/M", min_attempts=1)["questions"]
    assert qs and {q["specialty"] for q in qs} == {"E/M"}

    m = _get(client, "coder-matrix", specialty="IP-DRG")
    assert m["specialties"] == ["IP-DRG"] and m["specialty"] == "IP-DRG"
    assert len(m["coders"]) == 4                      # B2's coders never sat IP-DRG
    assert all(c["avg_score"] is None for c in m["coders"])
    assert all(c["specialties"]["IP-DRG"] == 100.0 for c in m["coders"])


def test_by_specialty_is_never_narrowed_by_its_own_filter(client, db):
    _seed(client, db)
    a = _get(client, "by-specialty")
    b = _get(client, "by-specialty", specialty="IP-DRG")
    assert a == b and {s["specialty"] for s in b["specialties"]} == {"IP-DRG", "E/M"}


def test_matrix_export_has_no_overall_column_under_a_specialty(client, db):
    from openpyxl import load_workbook
    _seed(client, db)
    def header(params):
        r = client.get("/assessment/analytics/coder-matrix.xlsx", params=params)
        ws = load_workbook(io.BytesIO(r.content)).active
        row = next(row for row in ws.iter_rows(values_only=True) if "Coder" in row)
        return [v for v in row if v is not None]
    assert header({"specialty": "IP-DRG"}) == ["Coder", "IP-DRG"]
    assert "Overall" in header({})


def test_batch_list_keeps_only_batches_that_carried_it(client, db):
    _seed(client, db)
    assert {b["batch_name"] for b in _get(client, "by-batch")["batches"]} == {"B1", "B2"}
    ip = _get(client, "by-batch", specialty="IP-DRG")
    [b1] = ip["batches"]
    assert b1["batch_name"] == "B1" and b1["pass_rate"] is None and b1["avg_score"] is None
    assert all(a["pass_rate"] is None and a["avg_score"] is None for a in b1["assessments"])


def test_batch_drill_tni_pdf_and_workbook_follow_the_specialty(client, db):
    from openpyxl import load_workbook
    _seed(client, db)
    whole = _get(client, "batch-drill", batch_name="B1")
    assert {t["topic"] for t in whole["tni"]["topics"]} == {"Sepsis", "MDM"}
    assert whole["score_basis"] == "paper_score"

    d = _get(client, "batch-drill", batch_name="B1", specialty="E/M")
    assert d["specialty"] == "E/M" and d["score_basis"] == "specialty_accuracy"
    assert d["all_topics"] == ["MDM"]
    assert [t["topic"] for t in d["tni"]["topics"]] == ["MDM"] and d["tni"]["specialty"] == "E/M"
    assert d["pass_rate"] is None and d["avg_score"] is None
    assert d["specialty_accuracy"] == {"correct": 0, "total": 8, "accuracy_pct": 0.0}
    # Each coder's figure is their E/M accuracy, not the paper's 50%.
    assert {r["latest_score"] for r in d["coder_rows"]} == {0.0}
    assert all(set(r["topics"]) == {"MDM"} for r in d["coder_rows"])

    pdf = client.get("/assessment/analytics/batch-report.pdf", params={"batch_name": "B1", "specialty": "E/M"})
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    wb = load_workbook(io.BytesIO(client.get("/assessment/analytics/batch-tni.xlsx",
                                             params={"batch_name": "B1", "specialty": "E/M"}).content))
    assert "E/M only" in wb["Topics"]["A1"].value
    assert [r[0] for r in wb["Topics"].iter_rows(min_row=4, values_only=True) if r[0]] == ["MDM"]


def test_batch_pdf_specialty_view_says_why_pass_rate_is_absent(client, db):
    from services.pdf_report_service import generate_assessment_batch_report_pdf
    import services.pdf_report_service as prs
    _seed(client, db)
    d = _get(client, "batch-drill", batch_name="B1", specialty="IP-DRG")
    seen = []
    real = prs._verdict_box
    prs._verdict_box = lambda h, detail, *a: (seen.append((h, detail)), real(h, detail, *a))[1]
    try:
        generate_assessment_batch_report_pdf(d)
    finally:
        prs._verdict_box = real
    [(headline, detail)] = seen
    assert headline == "STRONG" and "8 of 8" in detail and "not shown for one specialty" in detail


def test_an_unknown_specialty_empties_the_window_rather_than_ignoring_itself(client, db):
    _seed(client, db)
    o = _get(client, "overview", specialty="Surgery")
    assert o["total_sessions"] == 0 and o["specialty_accuracy"]["total"] == 0
    assert _get(client, "by-topic", specialty="Surgery")["topics"] == []
    assert _get(client, "by-batch", specialty="Surgery")["batches"] == []
