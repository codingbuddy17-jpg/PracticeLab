"""
The Auditor module brought level with the coder reports (user, 2026-12):

* the pass rate counts PEOPLE — each auditor once on their Audit Score — not
  sessions; an auditor has one session per cycle, so a three-cycle batch
  counted one person three times;
* E/M audit charts show the E/M level apart from procedures in Accuracy (DPO),
  as the coder's DPO does — display only, the totals do not move;
* the batch Excel carries an Auditor Scores tab, one row per auditor;
* the reports give a plain PASS / FAIL.
"""
import io
import uuid
from datetime import datetime

from openpyxl import load_workbook

from conftest import make_chart
from models import AuditResult
from models.auditor import AuditBatch, AuditSession
from models.charts import Specialty
from services.audit_scoring import score_chart


def _batch_with(db, people):
    """people: {name: [audit_accuracy per session]} — one chart per session."""
    batch = AuditBatch(name="Align", specialty=Specialty.IP_DRG, created_by="t")
    db.add(batch)
    db.flush()
    for name, scores in people.items():
        for s in scores:
            chart = make_chart(db, specialty="IP-DRG")
            sess = AuditSession(batch_id=batch.id, auditor_name=name,
                                specialty=Specialty.IP_DRG, token=uuid.uuid4().hex[:20])
            db.add(sess)
            db.flush()
            db.add(AuditResult(session_id=sess.id, chart_id=chart.id, batch_id=batch.id,
                               auditor_name=name, emp_id=None, specialty=Specialty.IP_DRG,
                               is_clean=False, audit_accuracy=s,
                               review_total=10, review_correct=int(s / 10),
                               review_score=s, feedback=[],
                               review_sections={"PDx": {"total": 10, "correct": int(s / 10)}},
                               scored_at=datetime(2026, 12, 1, 9)))
    db.commit()
    return batch.id


def test_the_pass_rate_counts_each_auditor_once(client, db):
    # Asha: three cycles all passing; Ben: one failing cycle. Per session that
    # read 3 of 4 (75%); per person it is 1 of 2.
    batch_id = _batch_with(db, {"Asha": [100, 100, 100], "Ben": [50]})
    body = client.get("/auditor/analytics/overview", params={"batch_id": batch_id}).json()
    assert body["verdict_count"] == 2
    assert body["pass_count"] == 1
    assert body["pass_rate"] == 50.0


def test_the_batch_excel_has_one_row_per_auditor(client, db):
    batch_id = _batch_with(db, {"Asha": [100, 100], "Ben": [50]})
    r = client.get(f"/auditor/batches/{batch_id}/export")
    assert r.status_code == 200, r.text
    wb = load_workbook(io.BytesIO(r.content))
    ws = wb["Auditor Scores"]
    head = [c.value for c in ws[3]]
    assert head[:7] == ["Auditor", "Emp ID", "Charts audited", "Audit Score %", "Result",
                        "Accuracy (DPO) %", "Detection rate %"]
    rows = {r[0]: r for r in ws.iter_rows(min_row=4, values_only=True) if r[0]}
    assert rows["Asha"][2] == 2 and rows["Asha"][4] == "PASS"
    assert rows["Ben"][4] == "FAIL"
    summary = {r[0]: r[1] for r in wb["Summary"].iter_rows(min_row=4, values_only=True)}
    assert summary["Passed"] == 1 and summary["Failed"] == 1 and summary["Auditors"] == 2


def test_the_batch_pdf_says_how_many_auditors_passed(client, db):
    import services.pdf_report_service as pdf
    batch_id = _batch_with(db, {"Asha": [100], "Ben": [50]})
    r = client.get(f"/auditor/batches/{batch_id}/report.pdf")
    assert r.status_code == 200 and r.content[:4] == b"%PDF"
    head, *_ = pdf._audit_batch_verdict({}, [{"audit_score": 100}, {"audit_score": 50}], 90)
    assert head == "1 OF 2 AUDITORS PASSED"
    assert pdf._audit_verdict({"audit_score": 95}, 90)[0] == "PASS"
    assert pdf._audit_verdict({"audit_score": 80}, 90)[0] == "FAIL"


def _em_claim():
    return {"pdx_code": "J18.9", "sdx": [],
            "cpt": [{"code": "99213", "modifier": ""}, {"code": "20610", "modifier": "RT"}]}


def test_em_audits_show_the_level_apart_from_procedures():
    gt = [{"section": "CPT", "action": "Revise", "line": 0, "field": "code",
           "claim_value": "99213", "correct_value": "99214"}]
    missed = score_chart(gt, [], claim=_em_claim())
    assert missed.review_sections["E/M"] == {"total": 1, "correct": 0, "score": 0.0}
    assert missed.review_sections["CPT"] == {"total": 1, "correct": 1, "score": 100.0}
    # Display only: the chart's totals are what one CPT section gave.
    assert (missed.review_correct, missed.review_total) == (2, 3)


def test_a_chart_with_no_em_line_keeps_one_cpt_section():
    claim = {"pdx_code": "J18.9", "sdx": [], "cpt": [{"code": "20610", "modifier": "RT"}]}
    s = score_chart([], [], claim=claim)
    assert "E/M" not in s.review_sections and s.review_sections["CPT"]["total"] == 1


def test_procedure_reads_as_procedure_unless_both_code_sets_appear():
    from services.audit_export import element_labels, procedure_label
    assert procedure_label("PCS", ["PDx", "PCS"]) == "Procedure"
    assert procedure_label("CPT", ["E/M", "CPT"]) == "Procedure"
    # Inpatient and outpatient work in one view: name the code set, or two
    # figures would carry one label.
    assert procedure_label("PCS", ["PCS", "CPT"]) == "Procedure (PCS)"
    assert procedure_label("CPT", ["PCS", "CPT"]) == "Procedure (CPT)"
    labels = {key: label for _k, key, label in element_labels(["PDx", "CPT"])}
    assert labels["CPT"] == "Procedure" and labels["E/M"] == "E/M code"
