"""
Every export uses one layout (2026-12 standardisation): title row 1, a note
on how to read it on row 2, headings on row 3 frozen and filtered, data from
row 4, sheet names with spaces. The content tests read through
xlsx_layout.load_content; this file checks the layout itself, raw.
"""
import io
from openpyxl import load_workbook

from services.audit_export import export_batch_results as audit_batch
from services.excel_service import export_batch_list, export_batch_results


def _check(ws):
    assert ws.cell(row=1, column=1).font.sz == 12 and ws.cell(row=1, column=1).font.b
    assert ws.cell(row=3, column=1).value, "headings belong on row 3"
    assert ws.freeze_panes and ws.freeze_panes.endswith("4")
    assert "_" not in ws.title


def test_practicelab_batch_results_layout():
    wb = load_workbook(io.BytesIO(export_batch_results("B", [
        {"coder_name": "A", "chart_number": "C1", "specialty": "IP-DRG", "pdx_score": 20,
         "sdx_score": 0, "pcs_score": 20, "drg_score": None, "total_score": 67, "pass_fail": "FAIL"}],
        weights={"pdx": 20, "sdx": 20, "pcs": 20, "drg": 40})))
    for ws in wb.worksheets:
        _check(ws)
    chart = wb["Results by Chart"]
    heads = [c.value for c in chart[3]]
    assert "DRG points (of 40)" in heads, "a component names what it is out of"
    assert chart.cell(row=4, column=heads.index("DRG points (of 40)") + 1).value == "NA"
    coder = wb["Coder Scores"]
    assert [c.value for c in coder[3]][:4] == ["Coder", "Charts coded", "Average score %", "Result"]


def test_auditor_and_practicelab_files_share_the_layout():
    wb = load_workbook(io.BytesIO(audit_batch("B", [], {"charts": 0})))
    for ws in wb.worksheets:
        _check(ws)
    wb = load_workbook(io.BytesIO(export_batch_list([{"name": "x"}])))
    _check(wb["Batches"])


def test_practicelab_analytics_workbook_holds_every_tab(client, db):
    """One workbook, a sheet per tab, assembled from the per-tab exports."""
    from conftest import make_chart
    from models import Specialty
    from test_practice_submission_phase3a import _add_answer_key, _coder_session, _entry
    chart = make_chart(db, specialty="IP-DRG", chart_number="WB001", category="Sepsis")
    _add_answer_key(db, chart, Specialty.IP_DRG)
    sess = _coder_session(client, Specialty.IP_DRG, chart.id)
    client.post(f"/practicelab/practice-sessions/{sess['session_id']}/submit",
                json={"entries": [_entry(chart.id, Specialty.IP_DRG)]})
    r = client.get("/practicelab/analytics/workbook.xlsx", params={"scope": "all"})
    assert r.status_code == 200, r.text
    names = load_workbook(io.BytesIO(r.content)).sheetnames
    for expected in ("Results", "By Coder", "Batch Performance", "Chart Signals"):
        assert expected in names, names
    assert any(n.startswith("Errors") for n in names), names
