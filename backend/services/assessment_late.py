"""
Adding someone to an assessment after its papers were generated.

Generation is left exactly as it is. A late person's paper is drawn from the
questions ALREADY on this assessment's papers rather than from the bank: the
settings that built the assessment (mix, filters, difficulty) are not stored,
so a fresh bank draw could produce a different kind of paper; and drawing from
the issued papers means any key correction or void already applied to a
question (services/assessment_rekey) comes with it, so the newcomer is graded
exactly as everyone else is.

The draw is random across all issued questions, the paper is the usual
length, and the question order and options are re-shuffled — so it is no one
colleague's paper, and a letter means nothing outside it, as on every paper.
"""
import copy
import random
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from models import (
    AssessmentQuestion, AssessmentSession, GeneratedAssessment,
    GeneratedAssessmentStudent,
)
from services.assessment_question_summary import LETTERS, option_text, parse_paper
from services.session_tokens import unique_token

SESSION_EXPIRY_HOURS = 8


def _identity(name: str, emp_id: Optional[str]) -> str:
    """The rule generation uses: employee id, else the name ignoring case."""
    return (emp_id or "").strip() or name.strip().casefold()


def _reshuffle(q: dict, may_shuffle: bool, rng: random.Random) -> dict:
    """The same question with its options in a new order and the key letters remapped."""
    out = copy.deepcopy(q)
    present = [L for L in LETTERS if option_text(q, L)]
    if not may_shuffle or len(present) < 2:
        return out
    texts = [option_text(q, L) for L in present]
    rng.shuffle(texts)
    new = dict(zip(present, texts))
    by_text = {t: L for L, t in new.items()}
    for L in present:
        out[f"option_{L.lower()}"] = new[L]
    for field in ("correct_answer", "original_correct_answer"):
        if q.get(field):
            out[field] = by_text.get(option_text(q, q[field]), q[field])
    return out


def _issued(db: Session, assessment_id: int):
    """Every question on this assessment's papers, the usual paper length, and shuffle rules."""
    slots = db.query(GeneratedAssessmentStudent).filter(
        GeneratedAssessmentStudent.assessment_id == assessment_id).all()
    papers = [p for p in (parse_paper(s.questions_json) for s in slots) if p]
    if not papers:
        raise HTTPException(400, "This assessment has no papers to draw a late paper from.")
    universe: Dict[str, dict] = {}
    for paper in papers:
        for q in paper:
            if q.get("question_id"):
                universe.setdefault(q["question_id"], q)
    length = Counter(len(p) for p in papers).most_common(1)[0][0]
    # Bank questions carry their shuffle setting in the bank; standalone ones on
    # the paper itself (generation's _shuffle_options / standalone path).
    bank = {q.question_id: bool(q.shuffle_options) for q in db.query(AssessmentQuestion).filter(
        AssessmentQuestion.question_id.in_(list(universe))).all()}
    return universe, length, bank


def build_late_paper(universe: Dict[str, dict], length: int, bank: Dict[str, bool],
                     rng: random.Random) -> List[dict]:
    ids = rng.sample(sorted(universe), min(length, len(universe)))
    out = []
    for qid in ids:
        q = universe[qid]
        may = bank.get(qid, q.get("shuffle_options", True) is not False)
        out.append(_reshuffle(q, may, rng))
    rng.shuffle(out)
    return out


def add_people(db: Session, assessment_id: int, people: List[dict], *,
               rng: Optional[random.Random] = None) -> dict:
    """
    Give each new person a paper and an Assessment ID. Someone already on the
    assessment (same employee id, or same name without one) is skipped, not
    duplicated — two rows for one person cannot be told apart in any report.
    """
    rng = rng or random.Random()
    assessment = db.query(GeneratedAssessment).filter(GeneratedAssessment.id == assessment_id).first()
    if not assessment:
        raise HTTPException(404, "Assessment not found")
    existing = db.query(AssessmentSession).filter(
        AssessmentSession.assessment_id == assessment_id).all()
    if not existing:
        raise HTTPException(400, "This assessment has no sessions yet — issue codes the usual way first.")
    taken = {_identity(s.coder_name, s.employee_id) for s in existing}
    taken |= {s.coder_name.strip().casefold() for s in existing if not s.employee_id}
    duration = Counter(s.duration_minutes for s in existing).most_common(1)[0][0]
    expires_at = datetime.now(timezone.utc) + timedelta(hours=SESSION_EXPIRY_HOURS)

    from routers.assessment_pkg.sessions import _make_token
    universe, length, bank = _issued(db, assessment_id)
    added, skipped = [], []
    for p in people:
        name = (p.get("coder_name") or "").strip()
        emp = (p.get("employee_id") or "").strip() or None
        if not name:
            continue
        key = _identity(name, emp)
        if key in taken or (not emp and name.casefold() in taken):
            skipped.append(name)
            continue
        taken.add(key)
        slot = GeneratedAssessmentStudent(assessment_id=assessment_id, student_label=name,
                                          questions_json=build_late_paper(universe, length, bank, rng))
        db.add(slot)
        db.flush()
        sess = AssessmentSession(
            session_token=unique_token(db, _make_token, "assessment_sessions", "session_token"),
            assessment_id=assessment_id, student_slot_id=slot.id,
            coder_name=name, employee_id=emp, duration_minutes=duration,
            expires_at=expires_at, status="pending")
        db.add(sess)
        db.flush()
        added.append({"session_id": sess.id, "coder_name": name, "employee_id": emp,
                      "session_token": sess.session_token,
                      "questions": len(parse_paper(slot.questions_json))})
    assessment.student_count = (assessment.student_count or 0) + len(added)
    return {"added": added, "skipped_duplicates": skipped,
            "duration_minutes": duration, "expires_at": expires_at.isoformat()}
