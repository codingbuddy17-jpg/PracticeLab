"""
The batch TNI as a workbook — the same build the screen and the PDF read
(services/assessment_tni.build_tni), so the three cannot disagree.

One row per thing on every sheet, and no cell holds one name per line, so a
batch of hundreds stays readable: the per-coder sheets are long rather than
tall. Trainer only, like the TNI itself.
"""
import io
from typing import List

from openpyxl import Workbook
from openpyxl.styles import Alignment

from services.assessment_tni import AMBER_AT, GREEN_AT, GAP_TEXT, SIGNAL_TEXT
from services.excel_style import (
    DIFFER_FILL, DIFFER_FONT, FAIL_FILL, FAIL_FONT, PASS_FILL, PASS_FONT, standard_sheet,
)

BAND_TEXT = {"red": "Red", "amber": "Amber", "green": "Green", None: "NA"}
# The house's semantic fills (services/excel_style), not new colours: pass for
# green, fail for red, "differs" amber for amber. Limited data is a column of
# its own, not a colour, so the band still reads at a glance.
BAND_FILL = {
    "red": (FAIL_FILL, FAIL_FONT),
    "amber": (DIFFER_FILL, DIFFER_FONT),
    "green": (PASS_FILL, PASS_FONT),
}
FLAG_TEXT = {"misleading": "Misleading", "skipped": "Often skipped",
             "very_hard": "Very hard", "strong_miss": "Strong coders miss it"}


def _na(v):
    return "NA" if v is None else v


def _band_of(pct):
    if pct is None:
        return None
    return "green" if pct >= GREEN_AT else ("amber" if pct >= AMBER_AT else "red")


def _paint(ws, col: int, bands: List):
    """Colour column `col` (1-based) by the band given per data row."""
    for i, band in enumerate(bands, start=4):
        fill = BAND_FILL.get(band)
        if fill:
            c = ws.cell(row=i, column=col)
            c.fill, c.font = fill


def _wrap(ws, cols):
    for row in ws.iter_rows(min_row=4):
        for c in row:
            c.alignment = Alignment(vertical="top", wrap_text=c.column in cols)


def tni_workbook(drill: dict) -> bytes:
    tni = drill["tni"]
    name = drill.get("batch_name") or "Batch"
    if drill.get("specialty"):
        # Every sheet title carries it, so a filtered workbook cannot be read
        # as the whole batch.
        name = f"{name} — {drill['specialty']} only"
    bands_note = (f"RAG: green {GREEN_AT:g}%+, amber {AMBER_AT:g}–{GREEN_AT:g}%, red below {AMBER_AT:g}%. "
                  f"Every answered topic is banded from this batch's answers; one with fewer than "
                  f"{tni['evidence']['min_answers']} answers or {tni['evidence']['min_questions']} questions is "
                  f"marked Limited data — re-check it on the next paper. Submitted papers only; a trainer's "
                  f"correction counts; a voided question counts for no one.")
    wb = Workbook()
    wb.remove(wb.active)
    questions = tni.get("questions") or {}

    # ── Topics ──
    rows, bands = [], []
    for t in tni["topics"]:
        cm = t.get("chart_matches")
        rows.append([
            t["topic"], BAND_TEXT[t["band"]], _na(t["accuracy_pct"]), t["correct"], t["total"],
            t["questions"], "Limited data" if t.get("limited") else "", GAP_TEXT.get(t["gap"], ""),
            len(t["weak_coders"]), t["coders_in_topic"], len(t["suspect_questions"]),
            cm["total"] if cm else 0,
            "; ".join(t["spellings"]) if len(t["spellings"]) > 1 else "",
            " ".join(t["insights"]),
        ])
        bands.append(t["band"])
    ws = standard_sheet(
        wb, "Topics", f"{name}: Training Need Identification",
        bands_note + " Weakest first. Action: what the evidence points to — a group refresher, 1:1 "
        "coaching for the named coders, checking the questions before teaching, or a re-check on the next "
        "paper where the data is limited.",
        ["Topic", "Band", "% correct", "Correct", "Answers", "Questions", "Evidence", "Action",
         f"Coders below {AMBER_AT:g}%", "Coders judged (2+ answers)", "Questions to check",
         "Chart Library matches", "Spellings merged", "Insights"],
        rows)
    _paint(ws, 2, bands)
    _wrap(ws, {14})
    ws.column_dimensions["N"].width = 90

    # ── Questions ──
    qrows, qbands = [], []
    for q in sorted(questions.values(), key=lambda q: (q["topic"].casefold(),
                                                       q["accuracy_pct"] if q["accuracy_pct"] is not None else 999)):
        tw = q.get("top_wrong")
        qrows.append([
            q["topic"], q["question_id"], q["question_text"], q["question_type"], q["difficulty"],
            _na(q["accuracy_pct"]), q["correct"], q["answers"],
            tw["text"] if tw else "", tw["count"] if tw else 0, q["wrong_count"], q["key_text"],
            ", ".join(FLAG_TEXT.get(f, f) for f in q["flags"]),
        ])
        qbands.append(_band_of(q["accuracy_pct"]))
    ws = standard_sheet(
        wb, "Questions", f"{name}: every question, by topic",
        "One row per question the batch was scored on, weakest first within each topic. Options are matched "
        "by text, because every coder saw them in a different order. Flags: "
        + "; ".join(f"{FLAG_TEXT[k]} — {v}" for k, v in SIGNAL_TEXT.items()) + ".",
        ["Topic", "Question ID", "Question", "Type", "Difficulty", "% correct", "Correct", "Answers",
         "Wrong answer most chosen", "Chosen by", "Wrong answers", "Correct answer", "Flags"],
        qrows)
    _paint(ws, 6, qbands)
    _wrap(ws, {3, 9, 12})
    ws.column_dimensions["C"].width = 60

    # ── Coder Actions: one row per coder per weak topic ──
    arows, abands = [], []
    for a in tni["coder_actions"]:
        for rank, t in enumerate(a["topics"], start=1):
            arows.append([
                a["coder_name"], a.get("employee_id") or "NA", _na(a["accuracy_pct"]), rank, t["topic"],
                t["accuracy_pct"], t["correct"], t["total"], _na(t["first_pct"]), _na(t["latest_pct"]),
                sum(m["times"] for m in t["missed"]),
            ])
            abands.append(t["band"])
    ws = standard_sheet(
        wb, "Coder Actions", f"{name}: each coder's weakest topics",
        f"Up to three topics per coder, weakest first, where the coder has {tni['evidence']['min_coder_answers']}+ "
        f"answers below {GREEN_AT:g}%. First/latest: the topic on the coder's first and latest paper of the "
        "batch (NA when it was on one paper only). The misses themselves are on Coder Misses. For trainers.",
        ["Coder", "Employee ID", "Overall %", "Rank", "Topic", "% correct", "Correct", "Answers",
         "First paper %", "Latest paper %", "Missed"],
        arows)
    _paint(ws, 6, abands)

    # ── Coder Misses: one row per missed question ──
    mrows = []
    for a in tni["coder_actions"]:
        for t in a["topics"]:
            for m in t["missed"]:
                q = questions.get(m["ref"], {})
                mrows.append([a["coder_name"], a.get("employee_id") or "NA", t["topic"],
                              q.get("question_id", ""), q.get("question_text", ""), m["chose"],
                              q.get("key_text", ""), m["times"]])
    ws = standard_sheet(
        wb, "Coder Misses", f"{name}: the questions behind each action",
        "One row per question a coder missed in one of their action topics (a question on several papers is one "
        "row, with how often it was missed). Filter by coder for a 1:1, "
        "or by topic for a group session.",
        ["Coder", "Employee ID", "Topic", "Question ID", "Question", "Their answer", "Correct answer",
         "Times missed"],
        mrows)
    _wrap(ws, {5, 6, 7})
    ws.column_dimensions["E"].width = 60

    # ── Weak Coders by Topic ──
    wrows, wbands = [], []
    for t in tni["topics"]:
        for w in t["weak_coders"]:
            wrows.append([t["topic"], BAND_TEXT[t["band"]], GAP_TEXT.get(t["gap"], ""),
                          w["coder_name"], w.get("employee_id") or "NA",
                          w["accuracy_pct"], w["correct"], w["total"]])
            wbands.append(_band_of(w["accuracy_pct"]))
    ws = standard_sheet(
        wb, "Weak Coders by Topic", f"{name}: who to include, topic by topic",
        f"One row per coder below {AMBER_AT:g}% in a topic, counting coders with "
        f"{tni['evidence']['min_coder_answers']}+ answers in it. Filter by topic to build a session list.",
        ["Topic", "Topic band", "Action", "Coder", "Employee ID", "% correct", "Correct", "Answers"],
        wrows)
    _paint(ws, 6, wbands)

    # ── Progress ──
    papers = tni["papers"]
    head = ["Topic", "Band"]
    for p in papers:
        head += [f"{p['name']} %", f"{p['name']} answers", f"{p['name']} change"]
    prow, pbands = [], []
    for t in tni["topics"]:
        cells = t.get("progress") or []
        if sum(1 for c in cells if c["total"]) < 2:
            continue
        r = [t["topic"], BAND_TEXT[t["band"]]]
        pb = []
        for c in cells:
            r += [_na(c["accuracy_pct"]), c["total"], _na(c["change"])]
            pb.append(c["band"])
        prow.append(r)
        pbands.append(pb)
    note = (f"The topic on each paper of the batch, in date order. A paper with fewer than "
            f"{tni['evidence']['min_cell_answers']} answers on a topic is coloured but limited, so no change "
            f"is measured from it; change is from the topic's previous paper with enough answers. Only topics on two or more papers are listed.")
    if len(papers) < 2:
        note = "This batch has one paper, so there is no progress to show yet."
    ws = standard_sheet(wb, "Progress", f"{name}: progress across the batch's papers", note, head, prow)
    for i, pb in enumerate(pbands, start=4):
        for j, band in enumerate(pb):
            fill = BAND_FILL.get(band)
            if fill:
                c = ws.cell(row=i, column=3 + j * 3)
                c.fill, c.font = fill

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
