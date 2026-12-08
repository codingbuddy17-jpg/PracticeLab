"""
Assessment export router — PDF test papers, answer keys, summary.
"""
import io
import zipfile
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak
)
from reportlab.lib import colors

import json as _json
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from services.excel_style import NAVY
from openpyxl.utils import get_column_letter

from database import get_db
from routers.assessment_pkg.security import require_passphrase
from services.assessment_scoring import (
    DEFAULT_PASS_THRESHOLD, effective_correct, is_voided, rescore_session,
)
from services.assessment_question_summary import question_summary
from services.assessment_rekey import change_question
from services.excel_style import standard_sheet, PASS_FILL, FAIL_FILL, PASS_FONT, FAIL_FONT
from services.timeutil import utc_now
from models import (
    GeneratedAssessment, GeneratedAssessmentStudent,
    AssessmentSession, AssessmentResponse, AssessmentResult, AssessmentAuditLog,
)
from services.download_headers import content_disposition

router = APIRouter()


def _get_assessment_or_404(assessment_id: int, db: Session) -> GeneratedAssessment:
    a = db.query(GeneratedAssessment).filter(GeneratedAssessment.id == assessment_id).first()
    if not a:
        raise HTTPException(status_code=404, detail="Assessment not found")
    return a


def _build_student_pdf(assessment_name: str, student_label: str, questions: List[Dict[str, Any]]) -> bytes:
    """Build a clean test paper PDF (no answers shown)."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        rightMargin=0.75 * inch,
        leftMargin=0.75 * inch,
        topMargin=0.75 * inch,
        bottomMargin=0.75 * inch,
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "title",
        parent=styles["Heading1"],
        fontSize=16,
        spaceAfter=4,
        textColor=colors.HexColor("#1e1b4b"),
    )
    sub_style = ParagraphStyle(
        "sub",
        parent=styles["Normal"],
        fontSize=10,
        textColor=colors.HexColor("#6b7280"),
        spaceAfter=16,
    )
    q_style = ParagraphStyle(
        "question",
        parent=styles["Normal"],
        fontSize=11,
        leading=14,
        spaceAfter=4,
        textColor=colors.HexColor("#111827"),
    )
    opt_style = ParagraphStyle(
        "option",
        parent=styles["Normal"],
        fontSize=10,
        leading=13,
        leftIndent=20,
        spaceAfter=2,
        textColor=colors.HexColor("#374151"),
    )
    ans_style = ParagraphStyle(
        "answer",
        parent=styles["Normal"],
        fontSize=10,
        leading=13,
        leftIndent=20,
        spaceAfter=2,
        textColor=colors.HexColor("#16a34a"),
    )

    story = [
        Paragraph(assessment_name, title_style),
        Paragraph(f"{student_label} &nbsp;|&nbsp; {len(questions)} Questions", sub_style),
    ]

    for i, q in enumerate(questions, start=1):
        story.append(Paragraph(f"<b>{i}.</b> {q['question_text']}", q_style))
        story.append(Paragraph(f"A. {q['option_a']}", opt_style))
        story.append(Paragraph(f"B. {q['option_b']}", opt_style))
        story.append(Paragraph(f"C. {q['option_c']}", opt_style))
        story.append(Paragraph(f"D. {q['option_d']}", opt_style))
        story.append(Spacer(1, 8))

    doc.build(story)
    buf.seek(0)
    return buf.read()


def _build_answer_key_pdf(assessment_name: str, students: List[GeneratedAssessmentStudent]) -> bytes:
    """Build consolidated answer key PDF for all students."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        rightMargin=0.75 * inch,
        leftMargin=0.75 * inch,
        topMargin=0.75 * inch,
        bottomMargin=0.75 * inch,
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "title",
        parent=styles["Heading1"],
        fontSize=16,
        spaceAfter=8,
        textColor=colors.HexColor("#1e1b4b"),
    )
    student_style = ParagraphStyle(
        "student",
        parent=styles["Heading2"],
        fontSize=12,
        spaceBefore=12,
        spaceAfter=6,
        textColor=colors.HexColor("#4f46e5"),
    )

    story = [Paragraph(f"Answer Key — {assessment_name}", title_style)]

    for student in students:
        story.append(Paragraph(student.student_label, student_style))
        questions = student.questions_json
        if isinstance(questions, str):
            import json
            questions = json.loads(questions)

        table_data = [["#", "QID", "Answer", "Specialty", "Topic"]]
        for i, q in enumerate(questions, start=1):
            table_data.append([
                str(i),
                q.get("question_id", ""),
                q.get("correct_answer", ""),
                q.get("specialty", ""),
                q.get("topic", "") or "",
            ])

        tbl = Table(
            table_data,
            colWidths=[0.4 * inch, 1.0 * inch, 0.7 * inch, 1.4 * inch, 2.2 * inch],
            repeatRows=1,
        )
        tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#4f46e5")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f9fafb")]),
            ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#e5e7eb")),
            ("ALIGN", (0, 0), (2, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))
        story.append(tbl)
        story.append(PageBreak())

    doc.build(story)
    buf.seek(0)
    return buf.read()


@router.get("/{assessment_id}/export-pdf")
def export_student_pdfs(assessment_id: int, db: Session = Depends(get_db)):
    """Download ZIP of per-student test PDFs (no answers)."""
    assessment = _get_assessment_or_404(assessment_id, db)
    students = db.query(GeneratedAssessmentStudent).filter(
        GeneratedAssessmentStudent.assessment_id == assessment_id
    ).all()

    if not students:
        raise HTTPException(status_code=404, detail="No student data found for this assessment")

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for student in students:
            questions = student.questions_json
            if isinstance(questions, str):
                import json
                questions = json.loads(questions)
            pdf_bytes = _build_student_pdf(assessment.assessment_name, student.student_label, questions)
            filename = f"{student.student_label}_{assessment.assessment_name.replace(' ', '_')}.pdf"
            zf.writestr(filename, pdf_bytes)

    zip_buf.seek(0)
    safe_name = assessment.assessment_name.replace(" ", "_")
    return StreamingResponse(
        zip_buf,
        media_type="application/zip",
        headers=content_disposition(f"{safe_name}_tests.zip", "tests.zip"),
    )


@router.get("/{assessment_id}/export-answer-key")
def export_answer_key(assessment_id: int, db: Session = Depends(get_db)):
    """Download combined answer key PDF for all students."""
    assessment = _get_assessment_or_404(assessment_id, db)
    students = db.query(GeneratedAssessmentStudent).filter(
        GeneratedAssessmentStudent.assessment_id == assessment_id
    ).all()

    if not students:
        raise HTTPException(status_code=404, detail="No student data found")

    pdf_bytes = _build_answer_key_pdf(assessment.assessment_name, students)
    safe_name = assessment.assessment_name.replace(" ", "_")
    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers=content_disposition(f"{safe_name}_answer_key.pdf", "answer_key.pdf"),
    )


@router.get("/{assessment_id}/export-responses.xlsx")
def export_responses_excel(assessment_id: int, db: Session = Depends(get_db)):
    """
    Download full per-question response breakdown for all coders — like MS Forms quiz export.
    One row per coder. Columns: Coder Name, Employee ID, Submitted At, Score %, Time (min),
    then for each question: Q# Text | Selected | Correct Answer | Result (✓/✗)
    """
    assessment = _get_assessment_or_404(assessment_id, db)

    # Load student question sets (question text + correct answer per slot)
    students = db.query(GeneratedAssessmentStudent).filter(
        GeneratedAssessmentStudent.assessment_id == assessment_id
    ).all()
    # Keyed by slot ID, not by coder name. Two coders can legitimately share a
    # name — the employee id is what tells them apart — and keying on the name
    # handed one of them the other's question set, so their answers were graded
    # against a paper they never sat.
    slot_questions: dict[int, list] = {}
    slot_by_label: dict[str, list] = {}
    for s in students:
        qs = s.questions_json
        if isinstance(qs, str):
            try:
                qs = _json.loads(qs)
            except Exception:
                qs = []
        qs = qs if isinstance(qs, list) else []
        slot_questions[s.id] = qs
        slot_by_label.setdefault(s.student_label, qs)   # only for pre-FK rows

    def questions_for(sess) -> list:
        """This coder's own paper, by slot; label lookup only where no slot FK exists."""
        if sess.student_slot_id and sess.student_slot_id in slot_questions:
            return slot_questions[sess.student_slot_id]
        return slot_by_label.get(sess.coder_name, [])

    # Load all sessions for this assessment
    sessions = db.query(AssessmentSession).filter(
        AssessmentSession.assessment_id == assessment_id
    ).order_by(AssessmentSession.coder_name).all()

    if not sessions:
        raise HTTPException(status_code=404, detail="No sessions found for this assessment")

    # Build response lookup: session_id -> {question_index: selected_answer}
    all_session_ids = [s.id for s in sessions]
    responses = db.query(AssessmentResponse).filter(
        AssessmentResponse.session_id.in_(all_session_ids)
    ).all()
    resp_map: dict[int, dict[int, AssessmentResponse]] = {}
    for r in responses:
        resp_map.setdefault(r.session_id, {})[r.question_index] = r

    # Results lookup: session_id -> AssessmentResult
    results = db.query(AssessmentResult).filter(
        AssessmentResult.session_id.in_(all_session_ids)
    ).all()
    result_map = {r.session_id: r for r in results}

    # Find max question count across all coders
    max_q = max((len(questions_for(s)) for s in sessions), default=0)
    pass_mark = float(assessment.pass_threshold) if assessment.pass_threshold else DEFAULT_PASS_THRESHOLD

    # ── Build workbook ────────────────────────────────────────────────────────
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Responses"

    # Styles
    hdr_font  = Font(bold=True, color="FFFFFF", size=10)
    # Was #1E3A5F, one of three header navies this app had grown.
    hdr_fill  = PatternFill("solid", fgColor=NAVY)
    q_hdr_fill = PatternFill("solid", fgColor="374151")
    pass_fill = PatternFill("solid", fgColor="D1FAE5")
    fail_fill = PatternFill("solid", fgColor="FEE2E2")
    correct_fill = PatternFill("solid", fgColor="ECFDF5")
    wrong_fill   = PatternFill("solid", fgColor="FFF1F2")
    thin = Side(style="thin", color="D1D5DB")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    left  = Alignment(horizontal="left",   vertical="top",    wrap_text=True)

    def hdr(cell, val, fill=None):
        cell.value = val
        cell.font = hdr_font
        cell.fill = fill or hdr_fill
        cell.alignment = center
        cell.border = border

    # ── Header row 1: fixed columns + question group labels ──────────────────
    fixed_cols = ["Coder Name", "Employee ID", "Status", "Submitted At",
                  "Score %", "Correct", "Total Q", "Time Taken", "Time (min)"]
    for ci, label in enumerate(fixed_cols, 1):
        hdr(ws.cell(row=1, column=ci), label)

    q_start_col = len(fixed_cols) + 1
    for qi in range(max_q):
        base = q_start_col + qi * 4
        hdr(ws.cell(row=1, column=base),     f"Q{qi+1} — Question",    q_hdr_fill)
        hdr(ws.cell(row=1, column=base + 1), f"Q{qi+1} Selected",      q_hdr_fill)
        hdr(ws.cell(row=1, column=base + 2), f"Q{qi+1} Correct Ans",   q_hdr_fill)
        hdr(ws.cell(row=1, column=base + 3), f"Q{qi+1} Result",        q_hdr_fill)
        ws.merge_cells(start_row=1, start_column=base, end_row=1, end_column=base)

    ws.row_dimensions[1].height = 36

    # ── Data rows ─────────────────────────────────────────────────────────────
    for row_i, sess in enumerate(sessions, 2):
        result = result_map.get(sess.id)
        resp   = resp_map.get(sess.id, {})
        questions = questions_for(sess)

        submitted_str = sess.submitted_at.strftime("%Y-%m-%d %H:%M") if sess.submitted_at else "—"
        secs = result.time_taken_seconds if result and result.time_taken_seconds else None
        time_hms  = (f"{secs // 3600:02}:{(secs % 3600) // 60:02}:{secs % 60:02}" if secs else "—")
        time_min  = round(secs / 60, 1) if secs else "—"
        score_pct = round(result.score_pct, 1) if result else None
        correct   = result.correct_count if result else "—"
        total_q   = result.total_questions if result else len(questions)
        status    = sess.status.capitalize() if sess.status else "—"

        # Judged against THIS paper's pass mark. It was a fixed 80, so a coder
        # could read green in the file and FAIL on the screen.
        row_fill = pass_fill if (score_pct is not None and score_pct >= pass_mark) else (fail_fill if score_pct is not None else None)

        def cell(col, val, fill=None, align=None):
            c = ws.cell(row=row_i, column=col, value=val)
            c.border = border
            c.alignment = align or center
            if fill:
                c.fill = fill
            if row_fill and not fill:
                c.fill = row_fill
            return c

        cell(1, sess.coder_name, align=left)
        cell(2, sess.employee_id or "—")
        cell(3, status)
        cell(4, submitted_str)
        cell(5, f"{score_pct}%" if score_pct is not None else "—")
        cell(6, correct)
        cell(7, total_q)
        cell(8, time_hms)
        cell(9, time_min)

        for qi, q in enumerate(questions):
            base = q_start_col + qi * 4
            r = resp.get(qi)
            selected = r.selected_answer if r else None
            correct_ans = q.get("correct_answer", "")

            # Map letter to full option text
            opt_map = {"A": q.get("option_a",""), "B": q.get("option_b",""),
                       "C": q.get("option_c",""), "D": q.get("option_d","")}
            selected_text  = f"{selected} — {opt_map.get(selected,'')}" if selected else "—"
            correct_text   = f"{correct_ans} — {opt_map.get(correct_ans,'')}" if correct_ans else "—"
            # The verdict that COUNTS, so a trainer's correction reaches the
            # export. Comparing the letters again would have produced a
            # spreadsheet that contradicted the score in the same row.
            is_correct = (effective_correct(r) if r and r.selected_answer else None)
            corrected = bool(r and r.override_is_correct is not None)
            result_symbol  = "✓ Correct" if is_correct else ("✗ Wrong" if is_correct is False else "—")
            if corrected:
                result_symbol += " (corrected)"
            if is_voided(q):
                # Counts for no one, so it must not read as right or wrong.
                is_correct = None
                result_symbol = "Voided, not scored"
            q_fill = correct_fill if is_correct else (wrong_fill if is_correct is False else None)

            c1 = ws.cell(row=row_i, column=base, value=q.get("question_text", ""))
            c1.border = border; c1.alignment = left
            c2 = ws.cell(row=row_i, column=base+1, value=selected_text)
            c2.border = border; c2.alignment = left; c2.fill = q_fill or PatternFill()
            c3 = ws.cell(row=row_i, column=base+2, value=correct_text)
            c3.border = border; c3.alignment = left
            c4 = ws.cell(row=row_i, column=base+3, value=result_symbol)
            c4.border = border; c4.alignment = center; c4.fill = q_fill or PatternFill()
            if is_correct is True:
                c4.font = Font(bold=True, color="166534")
            elif is_correct is False:
                c4.font = Font(bold=True, color="991B1B")

        ws.row_dimensions[row_i].height = 40

    # ── Column widths ─────────────────────────────────────────────────────────
    fixed_widths = [22, 14, 12, 18, 10, 10, 10, 12, 10]
    for ci, w in enumerate(fixed_widths, 1):
        ws.column_dimensions[get_column_letter(ci)].width = w
    for qi in range(max_q):
        base = q_start_col + qi * 4
        ws.column_dimensions[get_column_letter(base)].width = 48      # question text
        ws.column_dimensions[get_column_letter(base+1)].width = 28    # selected
        ws.column_dimensions[get_column_letter(base+2)].width = 28    # correct
        ws.column_dimensions[get_column_letter(base+3)].width = 12    # ✓/✗

    ws.freeze_panes = "A2"

    _question_sheets(wb, assessment_id, db, assessment.assessment_name)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    safe = assessment.assessment_name.replace(" ", "_")
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=content_disposition(f"{safe}_responses.xlsx", "responses.xlsx"),
    )


def _names(people: list, with_choice: bool = False) -> str:
    out = []
    for p in people:
        label = p["coder_name"] + (f" ({p['employee_id']})" if p.get("employee_id") else "")
        if with_choice:
            label += f" chose: {p.get('chose') or '(no answer)'}"
        if p.get("corrected"):
            label += " [corrected]"
        out.append(label)
    # One line, never wrapped: with a few hundred coders a name-per-line cell
    # made its row hundreds of lines tall. Answers by Person is the sheet for
    # reading names one at a time.
    return "; ".join(out)


def _question_sheets(wb, assessment_id: int, db: Session, name: str) -> None:
    """
    The two views keyed by QUESTION rather than by coder.

    The Responses sheet cannot answer "who missed this question": every coder
    sat a different set in a different order, so its Q3 column is a different
    question on every row. Question Summary gives one row per question with
    the people in each outcome; Answers by Person gives one row per coder per
    question, which filters and pivots by question, topic or person.
    """
    rows = question_summary(db, assessment_id)
    summary = []
    for q in rows:
        if q["voided"]:
            status = "Voided, not scored"
        else:
            status = "Key corrected" if q["rekey_history"] else ""
        summary.append([
            q["question_id"], q["topic"], q["specialty"], q["difficulty"], q["question_text"],
            q["correct_text"], status, q["papers"], q["total"], q["correct"],
            q["accuracy_pct"] if q["accuracy_pct"] is not None else "NA",
            len(q["skipped_by"]),
            "; ".join(f"{o['text']}: {o['count']}" for o in q["options"] if o["count"]),
            _names(q["correct_by"]), _names(q["wrong_by"], with_choice=True), _names(q["skipped_by"]),
        ])
    ws = standard_sheet(
        wb, "Question Summary", f"{name}: who answered each question",
        "One row per question, most-missed first. % correct is correct ÷ answered (submitted papers only); "
        "a trainer's correction counts; a voided question counts for no one. Options are matched by text, "
        "because every coder saw them in a different order.",
        ["Question ID", "Topic", "Specialty", "Difficulty", "Question", "Correct answer", "Status",
         "On papers", "Answered", "Correct", "% correct", "Not answered", "Answers chosen",
         "Answered correctly", "Answered wrong (and what they chose)", "Not answered (who)"],
        summary)
    # Wrap the question text only. The name and tally columns (13 onward) stay
    # on one line, so a row's height does not grow with the size of the batch.
    for row in ws.iter_rows(min_row=4):
        for c in row:
            c.alignment = Alignment(vertical="top", wrap_text=c.column < 13)

    people = []
    for q in rows:
        for outcome, group in (("Correct", q["correct_by"]), ("Wrong", q["wrong_by"]),
                               ("Not answered", q["skipped_by"])):
            for p in group:
                people.append([
                    p["coder_name"], p.get("employee_id") or "NA", q["question_id"], q["topic"],
                    q["difficulty"], q["question_text"],
                    p.get("chose") if outcome == "Wrong" else (q["correct_text"] if outcome == "Correct" else "NA"),
                    q["correct_text"], outcome + (" (corrected)" if p.get("corrected") else ""),
                ])
    people.sort(key=lambda r: (str(r[0]).lower(), str(r[2])))
    ws2 = standard_sheet(
        wb, "Answers by Person", f"{name}: every answer, one row per coder per question",
        "Filter by question to see who got it wrong, or by coder to see their misses. "
        "Voided questions are left out. Submitted papers only.",
        ["Coder", "Employee ID", "Question ID", "Topic", "Difficulty", "Question", "Their answer",
         "Correct answer", "Result"],
        people)
    for row in ws2.iter_rows(min_row=4, min_col=9, max_col=9):
        for c in row:
            ok = str(c.value or "").startswith("Correct")
            if str(c.value or "").startswith(("Correct", "Wrong")):
                c.fill = PASS_FILL if ok else FAIL_FILL
                c.font = PASS_FONT if ok else FAIL_FONT


@router.get("/{assessment_id}/question-summary")
def get_question_summary(assessment_id: int, db: Session = Depends(get_db)):
    """
    Per question: the correct answer, the option tally, and who answered it
    right, wrong (with their choice) or not at all. Open, like the rest of the
    trainer analytics, at the user's decision (2026-12); changing a question
    (below) stays passphrase-gated because it moves scores.
    """
    _get_assessment_or_404(assessment_id, db)
    return {"assessment_id": assessment_id, "questions": question_summary(db, assessment_id)}


class QuestionChange(BaseModel):
    action: str                       # rekey | void | unvoid
    reason: str
    trainer_name: str
    correct_text: Optional[str] = None   # rekey: the right option, by its text
    update_bank: bool = False


@router.post("/{assessment_id}/question/{question_id}/change")
def change_assessment_question(
    assessment_id: int, question_id: str, payload: QuestionChange,
    db: Session = Depends(get_db), _: None = Depends(require_passphrase),
):
    """
    Correct a question's key, or void it, across every paper of one assessment,
    re-grading what was already submitted. See services/assessment_rekey.
    """
    return change_question(
        db, assessment_id, question_id, action=payload.action,
        trainer=payload.trainer_name, reason=payload.reason,
        correct_text=payload.correct_text, update_bank=payload.update_bank)


@router.get("/{assessment_id}/session/{session_id}/review")
def get_session_review(assessment_id: int, session_id: int, db: Session = Depends(get_db)):
    """
    Return per-question review for one coder session — question, all options,
    what they selected, correct answer, whether they got it right.
    Used for the in-app post-submission review screen.
    """
    sess = db.query(AssessmentSession).filter(
        AssessmentSession.id == session_id,
        AssessmentSession.assessment_id == assessment_id,
    ).first()
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found")
    if sess.status not in ("submitted", "auto_submitted"):
        raise HTTPException(status_code=400, detail="Session not yet submitted")

    # Get questions for this coder
    slot = db.query(GeneratedAssessmentStudent).filter(
        GeneratedAssessmentStudent.id == sess.student_slot_id
    ).first()
    questions = []
    if slot:
        qs = slot.questions_json
        if isinstance(qs, str):
            try:
                qs = _json.loads(qs)
            except Exception:
                qs = []
        questions = qs if isinstance(qs, list) else []

    # Get responses
    responses = db.query(AssessmentResponse).filter(
        AssessmentResponse.session_id == session_id
    ).order_by(AssessmentResponse.question_index).all()
    resp_by_idx = {r.question_index: r for r in responses}

    # Get result
    result = db.query(AssessmentResult).filter(
        AssessmentResult.session_id == session_id
    ).first()

    review_questions = []
    for qi, q in enumerate(questions):
        resp = resp_by_idx.get(qi)
        selected = resp.selected_answer if resp else None
        correct  = q.get("correct_answer", "")
        opt_map  = {"A": q.get("option_a",""), "B": q.get("option_b",""),
                    "C": q.get("option_c",""), "D": q.get("option_d","")}
        review_questions.append({
            "index": qi,
            "question_id": q.get("question_id",""),
            "question_text": q.get("question_text",""),
            "difficulty": q.get("difficulty",""),
            "topic": q.get("topic",""),
            "options": [
                {"letter": k, "text": v,
                 "selected": k == selected,
                 "is_correct": k == correct}
                for k, v in opt_map.items()
            ],
            "selected_answer": selected,
            "correct_answer": correct,
            # What it counts as NOW — the trainer's verdict where one exists.
            "is_correct": (effective_correct(resp) if resp else False) and not is_voided(q),
            # What the grader decided, kept alongside so a correction reads as
            # a correction rather than as the original truth.
            "auto_is_correct": bool(resp.is_correct) if resp else False,
            "overridden": resp.override_is_correct is not None if resp else False,
            "override_reason": resp.override_reason if resp else None,
            "override_by": resp.override_by if resp else None,
            "override_at": (resp.override_at.isoformat()
                            if resp and resp.override_at else None),
            "answered": selected is not None,
            # Voided after the sitting: shown, never counted.
            "voided": is_voided(q),
            "key_corrected": bool(q.get("rekey_history")),
        })

    return {
        "assessment_id": assessment_id,
        "session_id": session_id,
        "coder_name": sess.coder_name,
        "employee_id": sess.employee_id,
        "submitted_at": sess.submitted_at.isoformat() if sess.submitted_at else None,
        "score_pct": result.score_pct if result else None,
        "correct_count": result.correct_count if result else None,
        "total_questions": result.total_questions if result else len(questions),
        "time_taken_seconds": result.time_taken_seconds if result else None,
        "corrections": sum(1 for q in review_questions if q["overridden"]),
        "questions": review_questions,
    }


class ResponseOverride(BaseModel):
    is_correct: bool
    reason: str
    trainer_name: str


@router.post("/{assessment_id}/session/{session_id}/response/{question_index}/override")
def override_response(
    assessment_id: int,
    session_id: int,
    question_index: int,
    payload: ResponseOverride,
    db: Session = Depends(get_db),
    _: None = Depends(require_passphrase),
):
    """
    Correct one graded answer, with a reason.

    Auto-grading compares letters; it cannot know that a key was wrong, or that
    a coder explained a defensible reading offline. The trainer's verdict is
    stored ALONGSIDE the grader's rather than replacing it, so the record shows
    a correction was made and by whom — a score that silently changed is worth
    less than one that shows its working.

    The justification is mandatory. A correction without a reason is
    indistinguishable from a mistake, and this is the one place a trainer can
    move a coder's result after the fact.
    """
    reason = (payload.reason or "").strip()
    if len(reason) < 5:
        raise HTTPException(
            status_code=400,
            detail="A justification is required — say why this answer is being corrected.",
        )
    trainer = (payload.trainer_name or "").strip()
    if not trainer:
        raise HTTPException(status_code=400, detail="Trainer name is required.")

    sess = db.query(AssessmentSession).filter(
        AssessmentSession.id == session_id,
        AssessmentSession.assessment_id == assessment_id,
    ).first()
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found")
    if sess.status != "submitted":
        raise HTTPException(
            status_code=400,
            detail="Only a submitted assessment can be corrected.",
        )

    resp = db.query(AssessmentResponse).filter(
        AssessmentResponse.session_id == session_id,
        AssessmentResponse.question_index == question_index,
    ).first()
    if not resp:
        raise HTTPException(status_code=404, detail="No answer recorded for that question")
    if resp.voided:
        # Counts for no one, so a verdict on it would change nothing and read
        # as if it did. Restore the question first if it should count again.
        raise HTTPException(status_code=400,
                            detail="This question is voided for the assessment, so it is not scored.")

    was = effective_correct(resp)
    resp.override_is_correct = payload.is_correct
    resp.override_reason = reason
    resp.override_by = trainer
    resp.override_at = utc_now()

    result = rescore_session(sess, db)
    db.add(AssessmentAuditLog(
        trainer_name=trainer,
        action="correct-answer",
        details=(f"{sess.coder_name}"
                 f"{f' ({sess.employee_id})' if sess.employee_id else ''} "
                 f"Q{question_index + 1} of assessment {assessment_id}: "
                 f"{'correct' if was else 'incorrect'} → "
                 f"{'correct' if payload.is_correct else 'incorrect'}. "
                 f"Reason: {reason}"),
    ))
    db.commit()

    return {
        "session_id": session_id,
        "question_index": question_index,
        "is_correct": payload.is_correct,
        "score_pct": result.score_pct if result else None,
        "correct_count": result.correct_count if result else None,
        "total_questions": result.total_questions if result else None,
    }


@router.get("/{assessment_id}/summary")
def get_assessment_summary(assessment_id: int, db: Session = Depends(get_db)):
    """Return stored assessment data for history/detail view."""
    assessment = _get_assessment_or_404(assessment_id, db)
    students = db.query(GeneratedAssessmentStudent).filter(
        GeneratedAssessmentStudent.assessment_id == assessment_id
    ).all()

    q_count = 0
    if students:
        first_qs = students[0].questions_json
        if isinstance(first_qs, list):
            q_count = len(first_qs)
        elif isinstance(first_qs, str):
            import json
            try:
                q_count = len(json.loads(first_qs))
            except Exception:
                q_count = 0

    return {
        "id": assessment.id,
        "assessment_name": assessment.assessment_name,
        "student_count": assessment.student_count,
        "generated_by": assessment.generated_by,
        "generated_at": assessment.generated_at.isoformat() if assessment.generated_at else None,
        "config_id": assessment.config_id,
        "questions_per_student": q_count,
        "students": [s.student_label for s in students],
    }
