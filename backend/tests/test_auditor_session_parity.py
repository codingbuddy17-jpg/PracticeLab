"""
Auditor session brought level with the coder session (user, 2026-11-19):
an optional chart flag, the configured pass line served rather than
hard-coded, and line detail in the auditor's own results (backlog B-001).
"""
from test_practice_submission_phase3a import _audit_batch, _audit_chart, _audit_work, _truth

TRAINER_ONLY = {"origin", "observed_coders", "drg_impacting", "entry", "source", "chart_type"}


def test_an_auditor_flag_is_saved_reloaded_and_shown_to_the_trainer(client, db):
    chart = _audit_chart(db, 11)
    opened = _audit_batch(client, [chart.id], clean_share=0)
    work = _audit_work(opened, {}, perfect=False)["charts"][0]
    work["flagged"] = True
    r = client.post(f"/auditor/sessions/{opened['session_id']}/save-draft", json={"charts": [work]})
    assert r.status_code == 200, r.text
    from models import AuditChartDraft
    assert db.query(AuditChartDraft).filter_by(session_id=opened["session_id"]).one().flagged is True
    sub = client.post(f"/auditor/sessions/{opened['session_id']}/submit", json={"charts": [work]})
    assert sub.status_code == 200, sub.text
    review = client.get(f"/auditor/sessions/{opened['session_id']}/review").json()
    assert review["charts"][0]["flagged"] is True


def test_the_flag_is_optional_and_never_scored(client, db):
    a, b = _audit_chart(db, 12), _audit_chart(db, 13)
    scores = []
    for chart, flag in ((a, True), (b, False)):
        opened = _audit_batch(client, [chart.id], clean_share=0)
        work = _audit_work(opened, _truth(client, opened["batch_id"]))
        work["charts"][0]["flagged"] = flag
        scores.append(client.post(f"/auditor/sessions/{opened['session_id']}/submit",
                                  json=work).json()["summary"]["audit_score"])
    assert scores[0] == scores[1]


def test_results_serve_the_configured_pass_line(client, db):
    chart = _audit_chart(db, 14)
    opened = _audit_batch(client, [chart.id], clean_share=0)
    sub = client.post(f"/auditor/sessions/{opened['session_id']}/submit",
                      json=_audit_work(opened, _truth(client, opened["batch_id"]))).json()
    assert sub["pass_threshold"] == 90
    review = client.get(f"/auditor/sessions/{opened['session_id']}/review").json()
    assert review["pass_threshold"] == 90


def test_a_missed_error_is_listed_with_the_right_answer_and_nothing_trainer_side(client, db):
    chart = _audit_chart(db, 15)
    opened = _audit_batch(client, [chart.id], clean_share=0)
    truth = _truth(client, opened["batch_id"])
    assert truth[chart.id], "an opportunity chart must carry a planting"
    sub = client.post(f"/auditor/sessions/{opened['session_id']}/submit",
                      json=_audit_work(opened, truth, perfect=False)).json()
    lines = sub["results"][0]["lines"]
    assert len(lines) == len(truth[chart.id])
    for line in lines:
        assert line["outcome"] == "missed"
        assert line.get("correct_value") or line.get("claim_value")
        assert not (TRAINER_ONLY & set(line))


def test_a_perfect_audit_lists_no_lines(client, db):
    """Listing correct finds would print the planting count of the chart."""
    chart = _audit_chart(db, 16)
    opened = _audit_batch(client, [chart.id], clean_share=0)
    sub = client.post(f"/auditor/sessions/{opened['session_id']}/submit",
                      json=_audit_work(opened, _truth(client, opened["batch_id"]))).json()
    assert sub["results"][0]["lines"] == []


# ── 2026-12: the auditor exports PracticeLab already had ──────────────────────
import io
from xlsx_layout import load_content


def _submitted(client, db, n, perfect=False, show=True):
    chart = _audit_chart(db, n)
    opened = _audit_batch(client, [chart.id], clean_share=0)
    r = client.post(f"/auditor/sessions/{opened['session_id']}/submit",
                    json=_audit_work(opened, _truth(client, opened["batch_id"]), perfect=perfect))
    assert r.status_code == 200, r.text
    from models import AuditSession
    return opened, db.query(AuditSession).get(opened["session_id"])


def test_trainer_review_workbook_lists_every_introduced_error(client, db):
    opened, sess = _submitted(client, db, 21, perfect=True)
    r = client.get(f"/auditor/sessions/{sess.id}/review/export")
    assert r.status_code == 200, r.text
    lines = load_content(r.content)["Lines"]
    outcomes = [row[1] for row in lines.iter_rows(min_row=2, values_only=True) if row[0]]
    assert outcomes and set(outcomes) == {"Found and corrected"}
    assert "Chart type" in [c.value for c in load_content(r.content)["Summary"][1]]


def test_auditor_workbook_hides_correct_finds_and_trainer_vocabulary(client, db):
    opened, sess = _submitted(client, db, 22, perfect=True)
    r = client.get(f"/auditor/sessions/by-token/{sess.token}/review/export")
    assert r.status_code == 200, r.text
    wb = load_content(r.content)
    assert [row for row in wb["Lines"].iter_rows(min_row=2, values_only=True) if row[0]] == []
    heads = {c.value for ws in wb.worksheets for c in ws[1]}
    assert not heads & {"Chart type", "Source", "DRG impact"}


def test_auditor_workbook_is_refused_until_results_are_released(client, db):
    opened, sess = _submitted(client, db, 23)
    sess.show_results_to_auditor = False
    db.commit()
    assert client.get(f"/auditor/sessions/by-token/{sess.token}/review/export").status_code == 403


def test_session_pdf_states_the_pass_mark_and_coder_scale(client, db, monkeypatch):
    import services.pdf_report_service as pdf
    seen = {}
    real_header, real_verdict = pdf._audit_header, pdf._audit_verdict
    monkeypatch.setattr(pdf, "_audit_header",
                        lambda el, title, subs: (seen.setdefault("subs", subs), real_header(el, title, subs))[1])
    monkeypatch.setattr(pdf, "_audit_verdict",
                        lambda summary, pt=80: seen.setdefault("verdict", real_verdict(summary, pt)))
    opened, sess = _submitted(client, db, 24)
    r = client.get(f"/auditor/sessions/{sess.id}/report.pdf")
    assert r.status_code == 200, r.text
    assert r.content[:4] == b"%PDF"
    assert "Pass mark: 90% Audit Score" in seen["subs"]
    assert seen["verdict"][0] in ("READY", "ON TRACK", "NEEDS COACHING", "AT RISK")


def test_batch_list_exports_every_matching_batch(client, db):
    _submitted(client, db, 25)
    r = client.get("/auditor/batches/export.xlsx")
    assert r.status_code == 200, r.text
    ws = load_content(r.content)["Batches"]
    assert ws.max_row >= 2 and ws.cell(row=1, column=1).value == "Name"


def test_topics_groups_by_chart_topic_and_pools_detection(client, db):
    _submitted(client, db, 31, perfect=True)
    _submitted(client, db, 32, perfect=False)
    body = client.get("/auditor/analytics/topics").json()
    audit = [t for t in body["topics"] if t["topic"] == "Audit"]
    assert audit, body
    t = audit[0]
    assert t["charts"] >= 2 and t["introduced"] >= 2
    assert t["detection_rate"] == round(t["found"] / t["introduced"] * 100, 2) or \
        abs(t["detection_rate"] - t["found"] / t["introduced"] * 100) < 0.01


def test_matrix_puts_each_auditor_against_each_specialty(client, db):
    _submitted(client, db, 33)
    body = client.get("/auditor/analytics/matrix", params={"group_by": "specialty"}).json()
    assert "IP-DRG" in body["columns"]
    row = body["rows"][0]
    assert row["cells"]["IP-DRG"]["charts"] >= 1
    assert client.get("/auditor/analytics/matrix", params={"group_by": "nope"}).status_code == 400


def test_the_analytics_workbook_carries_topics_and_matrix(client, db):
    _submitted(client, db, 34)
    r = client.get("/auditor/analytics/export")
    assert r.status_code == 200, r.text
    names = load_content(r.content).sheetnames
    assert "Topics" in names and "Matrix" in names


# ── 2026-12: auditors see results and DPO only when the batch allows it ──────

def _set(db, opened, show=None, dpo=None):
    from models import AuditBatch, AuditSession
    b = db.query(AuditBatch).get(opened["batch_id"])
    s = db.query(AuditSession).get(opened["session_id"])
    if show is not None:
        s.show_results_to_auditor = show
    if dpo is not None:
        b.use_dpo = dpo
    db.commit()
    return s


def test_unreleased_results_send_no_summary_and_no_rows(client, db):
    chart = _audit_chart(db, 41)
    opened = _audit_batch(client, [chart.id], clean_share=0)
    _set(db, opened, show=False)
    r = client.post(f"/auditor/sessions/{opened['session_id']}/submit",
                    json=_audit_work(opened, _truth(client, opened["batch_id"]))).json()
    assert r["summary"] is None and r["results"] == []


def test_released_without_dpo_hides_every_dpo_figure(client, db):
    chart = _audit_chart(db, 42)
    opened = _audit_batch(client, [chart.id], clean_share=0)
    _set(db, opened, show=True, dpo=False)
    r = client.post(f"/auditor/sessions/{opened['session_id']}/submit",
                    json=_audit_work(opened, _truth(client, opened["batch_id"]))).json()
    assert "audit_score" in r["summary"] and "review_score" not in r["summary"]
    assert all("review_score" not in row for row in r["results"])


def test_released_with_dpo_shows_it(client, db):
    chart = _audit_chart(db, 43)
    opened = _audit_batch(client, [chart.id], clean_share=0)
    _set(db, opened, show=True)
    assert client.patch(f"/auditor/batches/{opened['batch_id']}/dpo", json={"use_dpo": True}).status_code == 200
    r = client.post(f"/auditor/sessions/{opened['session_id']}/submit",
                    json=_audit_work(opened, _truth(client, opened["batch_id"]))).json()
    assert r["summary"]["review_score"] is not None
    assert r["results"][0]["review_score"] is not None


def test_the_auditors_notes_reach_their_results_and_exports(client, db):
    from xlsx_layout import load_content
    chart = _audit_chart(db, 51)
    opened = _audit_batch(client, [chart.id], clean_share=0)
    work = _audit_work(opened, _truth(client, opened["batch_id"]))
    work["charts"][0]["auditor_notes"] = "Checked the op note twice"
    client.post(f"/auditor/sessions/{opened['session_id']}/save-draft", json=work)
    r = client.post(f"/auditor/sessions/{opened['session_id']}/submit", json=work).json()
    assert r["results"][0]["auditor_notes"] == "Checked the op note twice"
    from models import AuditSession
    token = db.query(AuditSession).get(opened["session_id"]).token
    for url, sheet in ((f"/auditor/sessions/by-token/{token}/review/export", "Summary"),
                       (f"/auditor/sessions/{opened['session_id']}/review/export", "Summary"),
                       (f"/auditor/batches/{opened['batch_id']}/export", "Chart Results")):
        wb = load_content(client.get(url).content)
        assert "Checked the op note twice" in [v for row in wb[sheet].iter_rows(values_only=True) for v in row], url
