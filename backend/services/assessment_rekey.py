"""
Correcting a question's key, or voiding the question, on a paper already sat.

Each coder's paper is frozen at generation (GeneratedAssessmentStudent.
questions_json) so that editing the bank never changes an exam someone has
taken. The cost of that rule was that a wrong key found AFTER the sitting
could only be fixed one coder at a time, with a per-answer override. This
fixes it once for the whole assessment:

  rekey   the right answer is another option. It is chosen by TEXT, because
          option order is shuffled per coder, and each paper's letter is found
          from that text. Every submitted answer to the question is re-graded
          against it and every affected score recalculated.
  void    the question is broken or genuinely ambiguous. It stops counting for
          everyone: out of the score, out of the total, out of every accuracy
          figure. Answers are kept, so `unvoid` restores the paper exactly.

Scoped to ONE assessment. The same bank question on other papers is left
alone unless the trainer also asks to correct the bank, which changes papers
generated from now on, never papers already issued.

A trainer's per-answer correction still wins over the key: it was a judgement
about one coder's answer and the key change does not undo it. Coders still
sitting the paper are graded against the new key when they submit, because
scoring reads the frozen paper at submit time.

Moves scores, so every change is written to the assessment audit log with the
trainer's name and reason, and the paper keeps a history of its key.
"""
import copy
from typing import Dict, List, Optional

from fastapi import HTTPException
from sqlalchemy import case, false, true, update
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from models import (
    AssessmentAuditLog, AssessmentQuestion, AssessmentResponse,
    AssessmentResult, AssessmentSession, GeneratedAssessment,
    GeneratedAssessmentStudent,
)
from services.assessment_question_summary import LETTERS, option_text, parse_paper
from services.assessment_scoring import DEFAULT_PASS_THRESHOLD, apply_score, effective_correct
from services.timeutil import utc_now


def _letter_for(q: dict, text: str) -> Optional[str]:
    want = (text or "").strip()
    for letter in LETTERS:
        if option_text(q, letter) == want:
            return letter
    return None


def _chunks(ids: list, size: int = 500):
    for i in range(0, len(ids), size):
        yield ids[i:i + size]


def _passed(score: Optional[float], mark: float) -> Optional[bool]:
    return None if score is None else score >= mark


def change_question(db: Session, assessment_id: int, question_id: str, *,
                    action: str, trainer: str, reason: str,
                    correct_text: Optional[str] = None,
                    update_bank: bool = False) -> dict:
    """Apply `action` (rekey / void / unvoid) and return what moved."""
    if action not in ("rekey", "void", "unvoid"):
        raise HTTPException(400, "Action must be rekey, void or unvoid.")
    reason = (reason or "").strip()
    trainer = (trainer or "").strip()
    if len(reason) < 5:
        raise HTTPException(400, "A reason is required: say why the question is being changed.")
    if not trainer:
        raise HTTPException(400, "Trainer name is required.")

    paper_row = db.query(GeneratedAssessment).filter(GeneratedAssessment.id == assessment_id).first()
    if not paper_row:
        raise HTTPException(404, "Assessment not found")
    mark = float(paper_row.pass_threshold) if paper_row.pass_threshold else DEFAULT_PASS_THRESHOLD

    slots = db.query(GeneratedAssessmentStudent).filter(
        GeneratedAssessmentStudent.assessment_id == assessment_id).all()
    now = utc_now().isoformat()
    touched: Dict[int, Optional[str]] = {}     # slot id -> the key letter on that paper now
    old_text = new_text = None
    for slot in slots:
        paper = copy.deepcopy(parse_paper(slot.questions_json))
        hit = next((q for q in paper if q.get("question_id") == question_id), None)
        if hit is None:
            continue
        old_text = old_text or option_text(hit, hit.get("correct_answer"))
        if action == "rekey":
            letter = _letter_for(hit, correct_text or "")
            if letter is None:
                raise HTTPException(400, "That answer is not one of this question's options.")
            new_text = option_text(hit, letter)
            if letter != hit.get("correct_answer"):
                hit.setdefault("original_correct_answer", hit.get("correct_answer"))
                hit.setdefault("rekey_history", []).append({
                    "from": old_text, "to": new_text, "by": trainer, "at": now, "reason": reason})
                hit["correct_answer"] = letter
            touched[slot.id] = letter
        elif action == "void":
            if not hit.get("voided"):
                hit["voided"] = {"by": trainer, "at": now, "reason": reason}
            touched[slot.id] = None
        else:
            if hit.get("voided"):
                hit.setdefault("void_history", []).append(
                    {**hit["voided"], "restored_by": trainer, "restored_at": now, "restore_reason": reason})
                hit.pop("voided", None)
            touched[slot.id] = None
        slot.questions_json = paper
        flag_modified(slot, "questions_json")

    if not touched:
        raise HTTPException(404, "That question is not on this assessment.")
    if action == "rekey" and new_text == old_text:
        raise HTTPException(400, "That is already the answer key for this question.")

    # Re-grade the answers already submitted. Sessions not yet submitted are
    # graded against the corrected paper when they submit.
    #
    # Three queries for the whole assessment, then scored in memory: a batch of
    # 200 coders was ~800 round trips one coder at a time, which against the
    # production database is the better part of a minute (CLAUDE.md, executemany).
    papers = {s.id: parse_paper(s.questions_json) for s in slots if s.id in touched}
    sessions = db.query(AssessmentSession).filter(
        AssessmentSession.assessment_id == assessment_id,
        AssessmentSession.student_slot_id.in_(list(touched)),
    ).all()
    results = {r.session_id: r for r in db.query(AssessmentResult).filter(
        AssessmentResult.session_id.in_([s.id for s in sessions] or [-1])).all()}
    answers: Dict[int, List[AssessmentResponse]] = {}
    for r in db.query(AssessmentResponse).filter(
            AssessmentResponse.session_id.in_(list(results) or [-1])).all():
        answers.setdefault(r.session_id, []).append(r)
    # Scored in memory on detached copies, then written back in GROUPED
    # statements below. Left attached, the ORM would flush one UPDATE per
    # response and per result — psycopg2 sends an UPDATE batch one row per
    # round trip, the same cost the reads above were batched to avoid.
    for rows in answers.values():
        for r in rows:
            db.expunge(r)
    for res in results.values():
        db.expunge(res)

    moved: List[dict] = []
    to_correct = to_wrong = 0
    by_letter: Dict[str, List[int]] = {}       # rekey: sessions whose paper keys the answer as this letter
    score_groups: Dict[tuple, List[int]] = {}  # (correct, total, pct) -> result ids
    for sess in sessions:
        res = results.get(sess.id)
        if res is None:
            continue
        before_score = res.score_pct
        mine = answers.get(sess.id, [])
        if action == "rekey":
            by_letter.setdefault(touched[sess.student_slot_id], []).append(sess.id)
        r = next((x for x in mine if x.question_id == question_id), None)
        if r is not None:
            was = None if r.voided else effective_correct(r)
            if action == "rekey":
                letter = touched[sess.student_slot_id]
                r.is_correct = bool(r.selected_answer) and r.selected_answer == letter
            else:
                r.voided = action == "void"
            now_ok = None if r.voided else effective_correct(r)
            if was is not None and now_ok is not None and was != now_ok:
                if now_ok:
                    to_correct += 1
                else:
                    to_wrong += 1
        apply_score(res, mine, papers.get(sess.student_slot_id) or [])
        score_groups.setdefault((res.correct_count, res.total_questions, res.score_pct), []).append(res.id)
        if res.score_pct != before_score:
            moved.append({
                "coder_name": sess.coder_name, "employee_id": sess.employee_id,
                "score_before": before_score, "score_after": res.score_pct,
                "passed_before": _passed(before_score, mark),
                "passed_after": _passed(res.score_pct, mark),
            })

    # At most four statements for the answers (one per key letter) and one per
    # distinct score for the results — a few dozen at any batch size.
    R = AssessmentResponse.__table__
    if action == "rekey":
        for letter, ids in by_letter.items():
            for chunk in _chunks(ids):
                db.execute(update(R).where(R.c.question_id == question_id, R.c.session_id.in_(chunk))
                           .values(is_correct=case((R.c.selected_answer == letter, true()), else_=false())))
    else:
        ids = [s.id for s in sessions if s.id in results]
        for chunk in _chunks(ids):
            db.execute(update(R).where(R.c.question_id == question_id, R.c.session_id.in_(chunk))
                       .values(voided=(action == "void")))
    T = AssessmentResult.__table__
    for (correct, total, pct), ids in score_groups.items():
        for chunk in _chunks(ids):
            db.execute(update(T).where(T.c.id.in_(chunk))
                       .values(correct_count=correct, total_questions=total, score_pct=pct))

    bank_note = None
    if update_bank:
        bank = db.query(AssessmentQuestion).filter(AssessmentQuestion.question_id == question_id).first()
        if bank is None:
            bank_note = "Not in the question bank (a standalone question), so only this paper changed."
        elif action == "rekey":
            letter = _letter_for({f"option_{k.lower()}": getattr(bank, f"option_{k.lower()}") for k in LETTERS},
                                 new_text or "")
            if letter is None:
                bank_note = "The bank question's options have been edited since, so the bank key was not changed."
            else:
                bank.correct_answer = letter
                bank_note = f"Question bank key set to {letter}."
        elif action == "void":
            bank.status = "Inactive"
            bank_note = "Question retired in the bank (Inactive), so new papers will not draw it."
        else:
            bank_note = "Un-voiding does not change the bank; reactivate the question there if it is fixed."

    flips = sum(1 for m in moved if m["passed_before"] != m["passed_after"])
    verb = {"rekey": f"key changed from \"{old_text}\" to \"{new_text}\"",
            "void": "voided (counts for no one)",
            "unvoid": "restored (counts again)"}[action]
    db.add(AssessmentAuditLog(
        trainer_name=trainer, action=f"question-{action}",
        details=(f"Assessment {assessment_id} ({paper_row.assessment_name}), question {question_id}: "
                 f"{verb}. {len(moved)} score(s) changed, {flips} pass/fail result(s) changed."
                 f"{' ' + bank_note if bank_note else ''} Reason: {reason}"),
    ))
    db.commit()
    return {
        "assessment_id": assessment_id, "question_id": question_id, "action": action,
        "old_key": old_text, "new_key": new_text if action == "rekey" else None,
        "papers_changed": len(touched),
        "scores_changed": len(moved), "pass_fail_changed": flips,
        "answers_now_correct": to_correct, "answers_now_wrong": to_wrong,
        "changes": sorted(moved, key=lambda m: (m["coder_name"] or "").lower()),
        "bank": bank_note, "pass_mark": mark,
    }
