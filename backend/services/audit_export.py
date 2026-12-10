"""
Excel exports for the auditor module.

Every sheet carries its denominator. A rate on two opportunities and a rate on
twenty look identical in a spreadsheet cell, and once a figure has been pasted
into a deck nobody can tell which they are reading — so the counts travel with
the percentages rather than being left behind on the screen they came from.

NA is written as the literal text "NA", never as 0 or a blank. A cohort that
has never met a spurious code has no Delete Detection Rate, and both alternatives
say something false about them.
"""

import io
from typing import Any, Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from services.excel_style import NAVY
from openpyxl.utils import get_column_letter

HEADER_FILL = PatternFill("solid", fgColor=NAVY)
HEADER_FONT = Font(bold=True, color="FFFFFF", size=10)
TITLE_FONT = Font(bold=True, size=12)
NOTE_FONT = Font(italic=True, size=9, color="6B7280")


def _na(value: Optional[float]) -> Any:
    """None means the opportunity never existed — say so rather than imply zero."""
    return "NA" if value is None else value


def _audit_headline(row: dict):
    """Audit Score, falling back for older rows scored before review existed."""
    score = row.get("audit_score")
    return score if score is not None else row.get("audit_accuracy")


def _sheet(wb: Workbook, title: str, headers: list[str], rows: list[list],
           note: Optional[str] = None):
    """
    The house sheet layout (services.excel_style.standard_sheet): title, a
    note on how to read it, frozen and filtered headings on row 3. Sheet names
    take spaces, never underscores, as every other export in the app now does.
    """
    from services.excel_style import standard_sheet
    name = title.replace("_", " ")
    return standard_sheet(wb, name, name, note or "", headers, rows)


def _finish(wb: Workbook) -> bytes:
    if wb.active and wb.active.max_row == 1 and wb.active.max_column == 1 \
            and wb.active["A1"].value is None:
        wb.remove(wb.active)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ── batch results ────────────────────────────────────────────────────────────

AUDIT_ELEMENTS = [("section", "PDx", "PDx"), ("section", "SDx", "SDx"),
                  ("attr", "POA", "POA"), ("section", "PCS", "Procedure"),
                  ("section", "E/M", "E/M code"), ("section", "CPT", "Procedure"),
                  ("attr", "Modifier", "Modifier")]


def procedure_label(key: str, present, base: str = "Procedure") -> str:
    """
    PCS and CPT both read "Procedure" (user, 2026-12). Only a view holding
    both — inpatient and outpatient work together — names the code set, or
    two figures would carry one label.
    """
    if key in ("PCS", "CPT") and {"PCS", "CPT"} <= set(present):
        return f"{base} ({key})"
    return base


def element_labels(present) -> list:
    """AUDIT_ELEMENTS with the procedure label settled for these sections."""
    return [(k, key, procedure_label(key, present, label) if key in ("PCS", "CPT") else label)
            for k, key, label in AUDIT_ELEMENTS]


def _element(row: dict, kind: str, key: str):
    body = (row.get("sections" if kind == "section" else "attributes") or {}).get(key) or {}
    return body if body.get("total") else None


def export_batch_results(batch_name: str, charts: list[dict],
                         summary: Optional[dict] = None,
                         auditors: Optional[list] = None,
                         pass_threshold: Optional[float] = None) -> bytes:
    """
    The batch's figures as the reports show them (user, 2026-12): a Summary
    of the same tiles, one row per auditor in Auditor Scores — each auditor
    once, PASS or FAIL on their Audit Score — then one row per chart and the
    findings behind them.
    """
    wb = Workbook()
    auditors = auditors or []
    pt = pass_threshold
    judged = [a for a in auditors if _audit_headline(a) is not None]
    passed = sum(1 for a in judged if pt is not None and _audit_headline(a) >= pt)
    # Element columns are those the batch actually had.
    present = [(k, key, label) for k, key, label in element_labels(
                   [key for k, key, _l in AUDIT_ELEMENTS if summary and _element(summary, k, key)])
               if summary and _element(summary, k, key)]

    if summary:
        rows = [
            ["Auditors", len(auditors)],
            ["Charts audited", summary.get("charts", 0)],
            ["Audit Score %", _na(_audit_headline(summary))],
            ["Passed", passed],
            ["Failed", len(judged) - passed],
            ["Pass mark %", _na(pt)],
            ["Accuracy (DPO) %", _na(summary.get("review_score"))],
            ["Detection rate %", _na(summary.get("audit_accuracy"))],
            ["Clean chart score %", _na(summary.get("clean_accuracy"))],
            ["Opportunity chart score %", _na(summary.get("opportunity_accuracy"))],
            ["Over-calls", summary.get("over_calls", 0)],
        ]
        for k, key, label in present:
            rows.append([f"{label} %", _na(_element(summary, k, key).get("score"))])
        _sheet(wb, "Summary", ["Measure", "Value"], rows,
               note=f"Audit batch: {batch_name}. An auditor passes when their Audit Score "
                    "reaches the pass mark. NA = nothing to measure.")

    _sheet(wb, "Auditor Scores",
           ["Auditor", "Emp ID", "Charts audited", "Audit Score %", "Result",
            "Accuracy (DPO) %", "Detection rate %"] + [f"{label} %" for _k, _key, label in present],
           [[a.get("auditor_name"), a.get("emp_id") or "", a.get("charts", 0),
             _na(_audit_headline(a)),
             ("PASS" if _audit_headline(a) >= pt else "FAIL")
             if (_audit_headline(a) is not None and pt is not None) else "NA",
             _na(a.get("review_score")), _na(a.get("audit_accuracy"))]
            + [_na((_element(a, k, key) or {}).get("score")) for k, key, _label in present]
            for a in auditors],
           note="One row per auditor, ready to copy.")

    _sheet(wb, "Chart_Results",
           ["Auditor", "Emp ID", "Chart", "Chart type", "Error Detection Rate %",
            "Add found", "Add total", "Add %",
            "Revise found", "Revise total", "Revise %",
            "Delete found", "Delete total", "Delete %",
            "DRG found", "DRG total",
            "Over-calls", "Over-call tier", "Deduction %",
            "Query expected", "Query raised", "Query correct",
            "Found but corrected wrongly", "Query text", "Auditor notes"],
           [[
               c.get("auditor_name"), c.get("emp_id"), c.get("chart_number"),
               "Clean" if c.get("is_clean") else "Opportunity",
               c.get("audit_accuracy"),
               c.get("add_found"), c.get("add_planted"), _na(c.get("add_accuracy")),
               c.get("revise_found"), c.get("revise_planted"), _na(c.get("revise_accuracy")),
               c.get("delete_found"), c.get("delete_planted"), _na(c.get("delete_accuracy")),
               c.get("drg_impacting_found"), c.get("drg_impacting_planted"),
               c.get("over_calls"), c.get("over_call_tier") or "",
               c.get("over_call_deduction"),
               _bool(c.get("query_expected")), _bool(c.get("query_flagged")),
               _bool(c.get("query_correct")),
               c.get("detected_not_corrected"),
               c.get("query_text") or "", c.get("auditor_notes") or "",
           ] for c in charts],
           note="Detection-rate columns show found and total beside the percentage. "
                "NA means nothing of that kind was in the chart.")

    detail = []
    for c in charts:
        for entry in (c.get("outcomes") or []):
            # Over-call rows carry the AUDITOR's finding rather than a
            # planting: nothing was introduced there, which is the point of
            # them. Reading planting on those gave a row of blanks.
            p = entry.get("planting") or entry.get("finding") or {}
            detail.append([
                c.get("auditor_name"), c.get("chart_number"),
                p.get("section"), p.get("action"), p.get("field") or "code",
                (p.get("line") + 1) if isinstance(p.get("line"), int) else "",
                p.get("claim_value") or "", p.get("correct_value") or "",
                entry.get("outcome"),
                "Yes" if p.get("drg_impacting") else "No",
                "Real coder mistake" if p.get("origin") == "observed" else "Generated",
                p.get("observed_coders") or "",
            ])
    _sheet(wb, "Findings_Detail",
           ["Auditor", "Chart", "Section", "Action", "Field", "Line",
            "On the claim", "Correct value", "Outcome", "DRG impact",
            "Source", "Coders who made it"],
           detail,
           note="One row per error introduced, and what the auditor did about it.")

    return _finish(wb)


def _bool(v) -> str:
    return "" if v is None else ("Yes" if v else "No")


# ── analytics ────────────────────────────────────────────────────────────────

def export_analytics(overview: dict, batches: list[dict], auditors: list[dict],
                     detection: dict, specialties: Optional[list[dict]] = None,
                     chart_signals: Optional[list[dict]] = None,
                     topics: Optional[list[dict]] = None,
                     matrix: Optional[dict] = None) -> bytes:
    """The analytics tabs, one sheet each."""
    wb = Workbook()

    _sheet(wb, "Overview", ["Measure", "Value", "Basis"],
           [
               ["Charts scored", overview.get("charts", 0), ""],
               ["Auditors", overview.get("auditors", 0), ""],
               ["Batches", overview.get("batches", 0), ""],
               ["Audit Score", _na(overview.get("audit_score")),
                "weighted score used for verdict"],
               ["Accuracy (DPO)", _na(overview.get("review_score")),
                overview.get("review_basis", "")],
               ["Error Detection Rate", _na(overview.get("audit_accuracy")),
                overview.get("audit_accuracy_basis", "")],
               ["Clean Chart Score", _na(overview.get("clean_accuracy")),
                f"{overview.get('clean_charts', 0)} charts — restraint"],
               ["Opportunity Chart Score", _na(overview.get("opportunity_accuracy")),
                f"{overview.get('opportunity_charts', 0)} charts — detection"],
               ["Add Detection Rate", _na((overview.get("add") or {}).get("accuracy")),
                _pooled(overview.get("add"))],
               ["Revise Detection Rate", _na((overview.get("revise") or {}).get("accuracy")),
                _pooled(overview.get("revise"))],
               ["Delete Detection Rate", _na((overview.get("delete") or {}).get("accuracy")),
                _pooled(overview.get("delete"))],
               ["DRG-impacting Detection Rate", _na(overview.get("drg_accuracy")),
                f"{overview.get('drg_found', 0)}/{overview.get('drg_planted', 0)}"],
               ["Query Detection Rate", _na(overview.get("query_accuracy")),
                f"{overview.get('query_correct', 0)}/{overview.get('query_charts', 0)} charts"],
               ["Findings on correct items", overview.get("over_calls", 0), ""],
               ["Found but corrected wrongly", overview.get("detected_not_corrected", 0),
                "reported, not scored"],
               ["Opportunities", overview.get("opportunities", 0), ""],
           ])

    cols = ["Charts", "Audit Score", "Accuracy (DPO)", "Error Detection Rate",
            "Clean Chart Score", "Opportunity Chart Score",
            "Add found", "Add total", "Add %",
            "Revise found", "Revise total", "Revise %",
            "Delete found", "Delete total", "Delete %",
            "DRG-impacting Detection Rate", "Over-calls", "Opportunities", "Verdict"]

    def _row(r: dict) -> list:
        return [
            r.get("charts"), _na(r.get("audit_score")), _na(r.get("review_score")),
            _na(r.get("audit_accuracy")),
            _na(r.get("clean_accuracy")), _na(r.get("opportunity_accuracy")),
            (r.get("add") or {}).get("found"), (r.get("add") or {}).get("planted"),
            _na((r.get("add") or {}).get("accuracy")),
            (r.get("revise") or {}).get("found"), (r.get("revise") or {}).get("planted"),
            _na((r.get("revise") or {}).get("accuracy")),
            (r.get("delete") or {}).get("found"), (r.get("delete") or {}).get("planted"),
            _na((r.get("delete") or {}).get("accuracy")),
            _na(r.get("drg_accuracy")), r.get("over_calls"), r.get("opportunities"),
            r.get("pass_fail") or "not scored",
        ]

    if specialties is not None:
        _sheet(wb, "By_Specialty", ["Specialty", "Auditors", "Batches"] + cols,
               [[s.get("specialty"), s.get("auditors"), s.get("batches")] + _row(s)
                for s in specialties])

    _sheet(wb, "By_Batch", ["Batch", "Specialty", "Status", "Auditors"] + cols,
           [[b.get("name"), b.get("specialty"), b.get("status"), b.get("auditors")]
            + _row(b) for b in batches])

    _sheet(wb, "By_Auditor", ["Auditor", "Emp ID", "Batches"] + cols,
           [[a.get("auditor_name"), a.get("emp_id"), a.get("batches")] + _row(a)
            for a in auditors])

    _sheet(wb, "Detection_Patterns",
           ["Kind of error", "Introduced", "Caught", "Missed",
            "Corrected wrongly", "Caught %"],
           [[k.get("label"), k.get("planted"), k.get("found"), k.get("missed"),
             k.get("detected_not_corrected"), _na(k.get("accuracy"))]
            for k in (detection.get("by_kind") or [])])

    # ── clinical axes, one sheet each ────────────────────────────────────────
    #
    # In a workbook these are worth a sheet apiece: a trainer slicing by
    # chapter or root operation gets a pivot table for free, with none of it
    # built into the app. Absent rather than empty when nothing was described —
    # the code sets may not be loaded, and outpatient procedures are CPT.
    _axis_cols = ["Group", "Introduced", "Caught", "Missed",
                  "Corrected wrongly", "Caught %"]

    def _axis_rows(rows):
        return [[r.get("label"), r.get("planted"), r.get("found"),
                 r.get("missed"), r.get("detected_not_corrected"),
                 _na(r.get("accuracy"))] for r in (rows or [])]

    if detection.get("by_chapter"):
        _sheet(wb, "By_Chapter", _axis_cols, _axis_rows(detection["by_chapter"]))
    if detection.get("pcs_confusions"):
        _sheet(wb, "PCS_Confusions", _axis_cols,
               _axis_rows(detection["pcs_confusions"]))
    for axis, rows in (detection.get("pcs_axes") or {}).items():
        if rows:
            _sheet(wb, "PCS_" + axis.replace("_", " ").title().replace(" ", "_"),
                   _axis_cols, _axis_rows(rows))

    _sheet(wb, "Real_vs_Generated",
           ["Source", "Introduced", "Caught", "Missed", "Caught %"],
           [[o.get("label"), o.get("planted"), o.get("found"), o.get("missed"),
             _na(o.get("accuracy"))]
            for o in (detection.get("by_origin") or [])])

    if chart_signals is not None:
        _sheet(wb, "Chart_Signals",
               ["Chart", "Specialty", "Category", "Attempts", "Error Detection Rate %",
                "Clean", "Opportunity", "Opportunities", "Missed", "Over-calls",
                "Found but corrected wrongly", "Signal"],
               [[c.get("chart_number"), c.get("specialty"), c.get("category"),
                 c.get("attempts"), _na(c.get("audit_accuracy")),
                 c.get("clean_charts"), c.get("opportunity_charts"),
                 c.get("opportunities"), c.get("missed"), c.get("over_calls"),
                 c.get("detected_not_corrected"), c.get("signal")]
                for c in chart_signals])

    if topics is not None:
        _sheet(wb, "Topics",
               ["Topic", "Charts", "Auditors", "Audit Score %", "Found", "Introduced",
                "Error Detection Rate %", "Over-calls"],
               [[t["topic"], t["charts"], t["auditors"], _na(t["audit_score"]), t["found"],
                 t["introduced"], _na(t["detection_rate"]), t["over_calls"]] for t in topics],
               note="Audit performance by chart topic. Error Detection Rate pools found / introduced.")
    if matrix is not None:
        cols = matrix.get("columns") or []
        _sheet(wb, "Matrix", ["Auditor"] + cols + ["Overall"],
               [[r["auditor"]] + [_na((r["cells"].get(c) or {}).get("score")) for c in cols]
                + [_na(r["overall"])] for r in matrix.get("rows") or []],
               note="Audit Score % per auditor and specialty. NA means the auditor had no charts there.")
    return _finish(wb)


def _pooled(cell: Optional[dict]) -> str:
    cell = cell or {}
    return f"{cell.get('found', 0)}/{cell.get('planted', 0)} pooled"


# ── the error library ────────────────────────────────────────────────────────

def export_key_sets(sets: list[dict]) -> bytes:
    """Every authored error set, one row per error."""
    wb = Workbook()
    rows = []
    for k in sets:
        for m in (k.get("mutations") or []):
            rows.append([
                k.get("chart_number"), k.get("name"),
                m.get("section"), m.get("action"), m.get("field") or "code",
                (m.get("line") + 1) if isinstance(m.get("line"), int) else "",
                m.get("claim_value") or "", m.get("correct_value") or "",
                _bool(k.get("query_expected")), k.get("query_rationale") or "",
                "Yes" if k.get("always_plant") else "No",
                k.get("authored_by"),
            ])
        if not (k.get("mutations") or []):
            rows.append([
                k.get("chart_number"), k.get("name"), "", "", "", "", "", "",
                _bool(k.get("query_expected")), k.get("query_rationale") or "",
                "Yes" if k.get("always_plant") else "No", k.get("authored_by"),
            ])
    _sheet(wb, "Audit_Keys",
           ["Chart", "Set", "Section", "Action", "Field", "Line",
            "Shown on the claim", "Correct value", "Query expected",
            "Query rationale", "Always used", "Authored by"],
           rows,
           note="What the auditor must find. A set with no error rows is a correct "
                "claim that still needs a query.")
    return _finish(wb)


# ── 2026-12: the exports the Auditor module lacked beside PracticeLab ────────

_OUTCOME_LABEL = {
    "correct": "Found and corrected", "missed": "Missed",
    "detected_not_corrected": "Found but corrected wrongly", "over_call": "Not needed (over-call)",
}


def _where(p: dict) -> str:
    line = p.get("line")
    field = p.get("field")
    return "%s%s%s" % (p.get("section") or "",
                       f" {field}" if field and field != "code" else "",
                       f" line {line + 1}" if isinstance(line, int) and p.get("action") != "Add" else "")


def export_session_review(header: dict, charts: list[dict], trainer: bool,
                          show_dpo: bool = True) -> bytes:
    """
    One audit session, line by line — the auditor counterpart of PracticeLab's
    per-session review workbook.

    Two audiences, one builder. The TRAINER file lists every introduced error
    with its outcome, the chart type and over-calls. The AUDITOR file lists
    only what cost them (missed, corrected wrongly, not needed), exactly as
    their results screen does: a list of correct finds would print how many
    errors a chart carried, and chart type is never auditor vocabulary.
    """
    wb = Workbook()
    who = header.get("auditor_name") or ""
    summary_rows = []
    for c in charts:
        row = [c["chart_number"], _na(c.get("audit_score")), _na(c.get("audit_accuracy"))]
        if show_dpo:
            row.append(_na(c.get("review_score")))
        row += ["Yes" if c.get("flagged") else "", "Yes" if c.get("query_flag") else "",
                c.get("query_text") or "", c.get("auditor_notes") or ""]
        if trainer:
            row.insert(1, "Clean" if c.get("is_clean") else "Opportunity")
        summary_rows.append(row)
    heads = ["Chart", "Audit Score %", "Error Detection Rate %"] + (["Accuracy (DPO) %"] if show_dpo else [])
    heads += ["Flagged", "Query raised", "Query text", "Auditor notes"]
    if trainer:
        heads.insert(1, "Chart type")
    _sheet(wb, "Summary", heads, summary_rows,
           note=f"Audit session: {who}. Audit Score is what the pass mark "
                f"({header.get('pass_threshold')}%) is judged on; NA means nothing of that kind existed.")

    detail = []
    for c in charts:
        for m in c.get("outcomes") or []:
            kind = m.get("outcome")
            if not trainer and kind == "correct":
                continue
            p = (m.get("finding") if kind == "over_call" else m.get("planting")) or {}
            row = [c["chart_number"], _OUTCOME_LABEL.get(kind, kind), p.get("action") or "",
                   _where(p), p.get("claim_value") or "", p.get("correct_value") or "",
                   ((m.get("finding") or {}).get("correct_value") or "")
                   if kind == "detected_not_corrected" else ""]
            if trainer:
                row += ["Yes" if p.get("drg_impacting") else "", p.get("origin") or ""]
            detail.append(row)
    dheads = ["Chart", "Outcome", "Action", "Where", "On the claim", "Should be", "Auditor entered"]
    if trainer:
        dheads += ["DRG impact", "Source"]
    _sheet(wb, "Lines", dheads, detail,
           note=("Every introduced error and what the auditor did, plus over-calls." if trainer else
                 "What cost you, with the right answer. Lines you got right are not listed."))
    # The coder's review sheet, column for column: every line, right and
    # wrong, with what each code means (services/audit_review.py).
    from services.practice_review import STATUS_LABELS
    review = []
    for c in charts:
        for sec in (c.get("review") or {}).get("sections", []):
            for row in sec.get("rows", []):
                review.append([c["chart_number"], sec["title"], row.get("item", ""),
                               row.get("key", ""), row.get("key_desc") or "",
                               row.get("coded", ""), row.get("coded_desc") or "",
                               STATUS_LABELS.get(row["status"], row["status"]), row.get("note", "")])
    _sheet(wb, "Review", ["Chart", "Section", "Item", "Should read", "Description",
                          "You left it as", "Description", "Result", "Note"], review,
           note="Every line of every chart, as the coder's review shows it. Filter Result to see only errors.")
    return _finish(wb)


def export_batch_list(rows: list[dict]) -> bytes:
    """The audit batch list as filtered on screen — PracticeLab has had one."""
    wb = Workbook()
    _sheet(wb, "Batches",
           ["Name", "Specialty", "Status", "Allocation", "Auditors", "Charts / Auditor",
            "Charts assigned", "Charts scored", "Days open", "Created by", "Created", "Closed"],
           [[r.get("name"), r.get("specialty"), r.get("status"), r.get("allocation_mode"),
             r.get("auditors"), r.get("charts_per_auditor"), r.get("assigned"), r.get("scored"),
             _na(r.get("days_open")), r.get("created_by"),
             (r.get("created_at") or "")[:10], (r.get("closed_at") or "")[:10] or "NA"]
            for r in rows],
           note="The audit batch list as filtered on screen. Days open is NA for a closed batch.")
    return _finish(wb)
