"""
Who got each question of one assessment right, who got it wrong, and what
they chose instead.

Every coder sits a different random set in a different option order, so the
responses export's "Q3" column is a different question on every row and
cannot answer "who missed this question". This builds the view keyed by the
QUESTION instead. Built once and used by the trainer's drill-down and by the
"Question Summary" and "Answers by Person" sheets of the responses export,
so the screen and the file cannot disagree.

Options are compared by TEXT, never by letter: a letter only means something
against the paper it was served on.

Counting follows the module's own rules (services/assessment_scoring): a
trainer's correction is the verdict that counts, a voided question counts for
no one, and only submitted sessions are judged.
"""
import json
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from models import (
    AssessmentResponse, AssessmentSession, GeneratedAssessmentStudent,
)
from services.assessment_scoring import answered, effective_correct, is_voided

LETTERS = ("A", "B", "C", "D")


def parse_paper(raw) -> List[dict]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            return []
    return raw if isinstance(raw, list) else []


def option_text(q: dict, letter: Optional[str]) -> str:
    if not letter:
        return ""
    return str(q.get(f"option_{letter.lower()}") or "").strip()


def person(sess: AssessmentSession) -> dict:
    return {"session_id": sess.id, "coder_name": sess.coder_name,
            "employee_id": sess.employee_id}


def question_summary(db: Session, assessment_id: int) -> List[dict]:
    """
    One entry per distinct question on the assessment, most-missed first.

    Each carries the counts (correct / answered, accuracy), the option tally
    by text, and three lists of people: answered correctly, answered wrongly
    (with what they chose), and not answered.
    """
    slots = db.query(GeneratedAssessmentStudent).filter(
        GeneratedAssessmentStudent.assessment_id == assessment_id
    ).all()
    papers: Dict[int, List[dict]] = {s.id: parse_paper(s.questions_json) for s in slots}
    first_paper = papers[slots[0].id] if slots else []

    sessions = db.query(AssessmentSession).filter(
        AssessmentSession.assessment_id == assessment_id,
        AssessmentSession.status == "submitted",
    ).order_by(AssessmentSession.coder_name).all()
    responses = db.query(AssessmentResponse).filter(
        AssessmentResponse.session_id.in_([s.id for s in sessions] or [-1])
    ).all()
    by_session: Dict[int, Dict[str, AssessmentResponse]] = {}
    for r in responses:
        by_session.setdefault(r.session_id, {})[r.question_id] = r

    out: Dict[str, dict] = {}

    def entry(q: dict) -> dict:
        qid = q.get("question_id", "")
        e = out.get(qid)
        if e is None:
            e = out[qid] = {
                "question_id": qid,
                "question_text": q.get("question_text", ""),
                "topic": q.get("topic") or "Unknown",
                "specialty": q.get("specialty") or "Unknown",
                "difficulty": q.get("difficulty") or "Unknown",
                "correct_text": option_text(q, q.get("correct_answer")),
                "options": {},
                "voided": is_voided(q),
                "void_info": q.get("voided") if isinstance(q.get("voided"), dict) else None,
                "rekey_history": list(q.get("rekey_history") or []),
                "correct": 0, "total": 0, "papers": 0,
                "correct_by": [], "wrong_by": [], "skipped_by": [],
            }
            for letter in LETTERS:
                t = option_text(q, letter)
                if t:
                    e["options"].setdefault(t, 0)
        return e

    # Every question that was issued, even if nobody has submitted yet.
    for paper in papers.values():
        for q in paper:
            if q.get("question_id"):
                entry(q)

    for sess in sessions:
        paper = papers.get(sess.student_slot_id) or first_paper
        mine = by_session.get(sess.id, {})
        for q in paper:
            qid = q.get("question_id")
            if not qid:
                continue
            e = entry(q)
            e["papers"] += 1
            if e["voided"]:
                continue
            r = mine.get(qid)
            who = person(sess)
            if r is None or not answered(r):
                e["skipped_by"].append(who)
                continue
            e["total"] += 1
            chose = option_text(q, r.selected_answer)
            if chose:
                e["options"][chose] = e["options"].get(chose, 0) + 1
            if r.override_is_correct is not None:
                who["corrected"] = True
            if effective_correct(r):
                e["correct"] += 1
                e["correct_by"].append(who)
            else:
                who["chose"] = chose or "(no answer)"
                e["wrong_by"].append(who)

    rows = []
    for e in out.values():
        e["accuracy_pct"] = round(e["correct"] / e["total"] * 100, 1) if e["total"] else None
        e["options"] = [{"text": t, "count": n, "is_key": t == e["correct_text"]}
                        for t, n in sorted(e["options"].items(), key=lambda kv: -kv[1])]
        rows.append(e)
    rows.sort(key=lambda x: (x["voided"], x["accuracy_pct"] is None,
                             x["accuracy_pct"] if x["accuracy_pct"] is not None else 999))
    return rows
