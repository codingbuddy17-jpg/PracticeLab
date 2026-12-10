"""
Reports simplification (user, 2026-12), held through the real endpoints:

* E/M and ED Profee carry code accuracy (DPO): the E/M code, Dx and
  Procedure, every code one opportunity;
* a coder passes the batch on their AVERAGE score against the pass mark;
* the batch switch dpo_reports (on by default) takes DPO out of the results,
  the batch PDF data, the Excel and analytics when it is off;
* the Excel has a Coder Scores tab: coder, charts coded, average score,
  result, then code accuracy overall and per element.
"""
import io

import pytest
from openpyxl import load_workbook

from conftest import make_chart
from models import Batch, GradingResult, Specialty
from test_practice_submission_phase3a import _coder_session, _em_entry, _em_key_payload

SPECS = [Specialty.EM, Specialty.ED_PROFEE]


def _em_submit(client, db, spec, number, entry_changes=None):
    chart = make_chart(db, specialty=spec.value, chart_number=number)
    db.commit()
    assert client.post("/practicelab/em/answer-key",
                       json=_em_key_payload(chart.id, spec)).status_code == 200
    session = _coder_session(client, spec, chart.id)
    entry = _em_entry(chart.id, spec)
    entry["em_data"].update(entry_changes or {})
    r = client.post(f"/practicelab/practice-sessions/{session['session_id']}/submit",
                    json={"entries": [entry]})
    assert r.status_code == 200, r.text
    return chart, session


def _row(db, session, chart):
    db.expire_all()
    return (db.query(GradingResult)
            .filter(GradingResult.batch_id == session["batch_id"],
                    GradingResult.chart_id == chart.id).one())


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.value)
def test_em_charts_store_code_accuracy(client, db, spec):
    chart, s = _em_submit(client, db, spec, f"RDPO{spec.name[:3]}")
    g = _row(db, s, chart)
    assert (g.dpo_em_correct, g.dpo_em_total) == (1, 1)
    assert g.dpo_dx_total and g.dpo_dx_correct == g.dpo_dx_total
    assert g.dpo_overall_accuracy == 100.0


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.value)
def test_a_wrong_em_code_is_one_defect(client, db, spec):
    chart, s = _em_submit(client, db, spec, f"RDPW{spec.name[:3]}",
                          entry_changes={"em_code": "99204"})
    g = _row(db, s, chart)
    assert (g.dpo_em_correct, g.dpo_em_total) == (0, 1)
    assert g.dpo_overall_accuracy < 100


def test_batch_results_carry_the_em_element(client, db):
    chart, s = _em_submit(client, db, Specialty.EM, "RDPBATCH")
    d = client.get(f"/practicelab/batches/{s['batch_id']}/results").json()
    assert d["dpo_shown"] is True
    assert d["batch_summary"]["dpo"]["em_total"] == 1
    assert d["coder_summaries"][0]["cumulative_dpo"]["overall_accuracy"] == 100.0


def test_switched_off_the_reports_carry_no_dpo(client, db):
    chart, s = _em_submit(client, db, Specialty.EM, "RDPOFF")
    bid = s["batch_id"]
    assert client.patch(f"/practicelab/batches/{bid}/scoring",
                        json={"use_dpo": False, "dpo_reports": False}).status_code == 200
    d = client.get(f"/practicelab/batches/{bid}/results").json()
    assert d["batch_summary"]["dpo"] is None
    assert all(c["cumulative_dpo"] is None for c in d["coder_summaries"])
    assert client.get(f"/practicelab/batches/{bid}/insights").json()["dpo"] is None
    wb = load_workbook(io.BytesIO(client.get(f"/practicelab/batches/{bid}/results/export").content))
    heads = [c.value for c in wb["Coder Scores"][3]]
    assert not any("DPO" in str(h) for h in heads), heads
    # Analytics leave the batch out of DPO, and the score is untouched.
    prof = client.get("/practicelab/analytics/coder-summary",
                      params={"coder_name": "Coder One", "scope": "all"}).json()
    assert prof["cumulative_dpo"] is None
    assert prof["weighted_accuracy"] == 100.0


def test_the_excel_coder_scores_tab(client, db):
    chart, s = _em_submit(client, db, Specialty.ED_PROFEE, "RDPXL")
    r = client.get(f"/practicelab/batches/{s['batch_id']}/results/export")
    wb = load_workbook(io.BytesIO(r.content))
    ws = wb["Coder Scores"]
    heads = [c.value for c in ws[3]]
    assert heads[:5] == ["Coder", "Charts coded", "Average score %", "Result",
                         "Code accuracy (DPO) %"]
    assert "E/M code %" in heads and "Dx %" in heads
    row = [c.value for c in ws[4]]
    assert row[0] == "Coder One" and row[1] == 1 and row[3] == "PASS"
    summary = {r[0].value: r[1].value for r in wb["Summary"].iter_rows(min_row=4)}
    assert summary["Passed"] == 1 and summary["Code accuracy (DPO) %"] == 100.0


def test_the_batch_pdf_and_insights_follow_the_average_rule(client, db):
    chart, s = _em_submit(client, db, Specialty.EM, "RDPPDF")
    ins = client.get(f"/practicelab/batches/{s['batch_id']}/insights").json()
    assert ins["batch_summary"]["coders_passed"] == 1
    assert ins["dpo"]["overall_accuracy"] == 100.0
    pdf = client.get(f"/practicelab/batches/{s['batch_id']}/insights/report.pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    coder = client.get("/practicelab/analytics/coder-report.pdf",
                       params={"coder_name": "Coder One", "scope": "all"})
    assert coder.status_code == 200 and coder.content[:4] == b"%PDF"


def test_create_batch_defaults_dpo_on_for_reports_off_for_coders(client, db):
    r = client.post("/practicelab/batches", json={
        "name": "Defaults", "specialty": "E/M", "charts_per_coder": 1,
        "coders": [{"name": "A", "emp_id": "E1"}], "created_by": "t"})
    b = db.query(Batch).filter(Batch.id == r.json()["batch_id"]).one()
    assert b.dpo_reports is True and b.use_dpo is False


def test_the_batch_pdf_describes_its_missed_codes(client, db):
    """The batch report's Top Missed Codes table printed "What it is" and
    "Chapter" columns that nothing filled: the batch insights never looked
    the codes up, while the coder report always had."""
    from models import (BatchStatus, Chart, ChartStatus, Difficulty,
                        GradingSection, GradingFeedback, IssueType, PassFail)
    from models.codes import CodeDescription
    db.add(CodeDescription(code_system="ICD10CM", code="N179",
                           description="Acute kidney failure, unspecified",
                           short_description="Acute kidney failure, unsp",
                           chapter="Diseases of the genitourinary system"))
    c = Chart(chart_number="RDPDESC", specialty=Specialty.IP_DRG, category="C",
              difficulty=Difficulty.INTERMEDIATE, status=ChartStatus.ACTIVE, uploaded_by="t")
    b = Batch(name="Desc", specialty=Specialty.IP_DRG, status=BatchStatus.OPEN,
              created_by="t", charts_per_coder=1, is_direct_assignment=False,
              use_weighted=True, use_dpo=False, force_closed=False)
    db.add_all([c, b]); db.commit()
    g = GradingResult(batch_id=b.id, coder_name="Asha", chart_id=c.id,
                      specialty=Specialty.IP_DRG, total_score=80, pass_fail=PassFail.PASS)
    db.add(g); db.commit()
    db.add(GradingFeedback(result_id=g.id, section=GradingSection.SDX,
                           issue_type=IssueType.MISSED, ak_code="N17.9"))
    db.commit()
    ins = client.get(f"/practicelab/batches/{b.id}/insights").json()
    missed = {m["code"]: m for m in ins["team_errors"]["top_missed_codes"]}
    assert missed["N17.9"]["description"] == "Acute kidney failure, unsp"
    assert missed["N17.9"]["chapter"] == "Diseases of the genitourinary system"
