"""
Assessment Take router — coder-facing public endpoints.
No authentication required; access is controlled by session token validity.
"""
import json
from datetime import datetime, timezone
from services.timeutil import as_utc
from services.assessment_scoring import score_session
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from database import get_db
from services import session_claim
from services import assessment_release
from models import (
    AssessmentSession, AssessmentResponse, AssessmentResult,
    GeneratedAssessment, GeneratedAssessmentStudent,
)

router = APIRouter()



def _coder_score(s: AssessmentSession, db: Session) -> Optional[dict]:
    """
    The result this coder is allowed to see, or None.

    Nothing until the trainer releases results — on submit, chosen at
    generation, or later from the Sessions tab (services/assessment_release).
    Released, the score stays for good; the review of wrong answers names the
    correct ones and papers are reused, so it shows only within its window.
    """
    paper = db.query(GeneratedAssessment).filter(
        GeneratedAssessment.id == s.assessment_id).first()
    if assessment_release.visible_from(paper, s) is None:
        return None
    res = db.query(AssessmentResult).filter(
        AssessmentResult.session_id == s.id).first()
    if not res:
        return None
    pct = round(res.score_pct, 1)
    # The paper's own bar, not a module constant — see GeneratedAssessment.
    threshold = paper.pass_threshold
    return {
        "score_pct": pct,
        "correct_count": res.correct_count,
        "total_questions": res.total_questions,
        "pass_threshold": threshold,
        # NA, not False, when the paper never set a bar. A missing threshold
        # is an unanswered question, and rendering it as a fail is a lie.
        "passed": None if threshold is None else pct >= threshold,
        **_review(s, paper, db),
    }


def _review(s: AssessmentSession, paper: GeneratedAssessment, db: Session) -> dict:
    """The wrong-answer review while its window is open; empty once it closes."""
    until = assessment_release.review_until(paper, s)
    if not assessment_release.review_open(paper, s):
        return {"review": None, "review_until": None,
                "review_closed": until is not None}
    responses = db.query(AssessmentResponse).filter(
        AssessmentResponse.session_id == s.id).all()
    return {
        "review": assessment_release.wrong_answers(_questions_for_session(s, db), responses),
        "review_until": until.isoformat(),
        "review_closed": False,
    }


def _get_session(token: str, db: Session) -> AssessmentSession:
    s = db.query(AssessmentSession).filter(AssessmentSession.session_token == token).first()
    if not s:
        raise HTTPException(status_code=404, detail="Assessment not found. Check your session ID.")
    return s


def _claim(s: AssessmentSession, device: str, now: datetime) -> None:
    """
    One browser works a paper at a time.

    The session code was the whole credential, so the same code opened on a
    second machine let two people sit one paper — or one person sit it with a
    colleague answering beside them. Starting, answering and submitting all
    claim it; another browser is refused until the first goes quiet or a
    trainer releases it (POST /assessment/sessions/{id}/release). An empty
    device (an older page) is let through unprotected, as before.
    """
    if not device:
        return
    s.active_device = session_claim.check(s.active_device, s.last_seen_at, device, now)
    s.last_seen_at = now


def _questions_for_session(session: AssessmentSession, db: Session):
    """Return this coder's dedicated shuffled question set via direct slot lookup."""
    if session.student_slot_id:
        slot = db.query(GeneratedAssessmentStudent).filter(
            GeneratedAssessmentStudent.id == session.student_slot_id
        ).first()
    else:
        # Fallback for sessions created before the slot FK was introduced
        slot = db.query(GeneratedAssessmentStudent).filter(
            GeneratedAssessmentStudent.assessment_id == session.assessment_id
        ).first()

    if not slot:
        raise HTTPException(status_code=404, detail="No questions found for this assessment.")

    qs = slot.questions_json
    if isinstance(qs, str):
        qs = json.loads(qs)
    return qs


# Fields a coder must never be sent. correct_answer is the obvious one.
# difficulty is trainer metadata: it exists so a trainer can build a balanced
# paper, and telling a coder mid-question that this one is "Hard" invites them
# to second-guess an answer they had right — it grades their nerve rather than
# their coding.
#
# A key corrected after generation leaves its history on the frozen paper
# (services/assessment_rekey): the old and new answers in words, and the
# original letter. A coder still sitting the paper must receive none of it —
# rekey_history names the right answer outright.
_TRAINER_ONLY_FIELDS = {"correct_answer", "difficulty", "original_correct_answer",
                        "rekey_history", "voided", "void_history"}


def _strip_answers(questions: list) -> list:
    """Remove trainer-only fields from questions before sending to the coder."""
    return [
        {k: v for k, v in q.items() if k not in _TRAINER_ONLY_FIELDS}
        for q in questions
    ]


# ── GET /take/{token} ─────────────────────────────────────────────────────────

@router.get("/take/{token}")
def get_session_info(token: str, db: Session = Depends(get_db)):
    """
    Validate token and return session metadata.
    Does NOT start the timer — coder must call /start.
    """
    s = _get_session(token, db)
    now = datetime.now(timezone.utc)

    if s.status == "submitted":
        return {
            "session_token": s.session_token,
            "coder_name": s.coder_name,
            "employee_id": s.employee_id,
            "status": "submitted",
            "duration_minutes": s.duration_minutes,
            "expires_at": s.expires_at.isoformat(),
            "started_at": s.started_at.isoformat() if s.started_at else None,
            "time_limit_ends_at": s.time_limit_ends_at.isoformat() if s.time_limit_ends_at else None,
            "time_remaining_seconds": None,
            "total_questions": 0,
            # Re-opening the link after submitting shows the same thing the
            # submit screen did, rather than less.
            "result": _coder_score(s, db),
        }

    # "expired" is what the sweep writes once the window lapses; the clock
    # check covers a code the sweep has not reached yet. Both read the same.
    if s.status == "expired" or (s.status == "pending" and now > as_utc(s.expires_at)):
        raise HTTPException(
            status_code=410,
            detail="This assessment session has expired. Please contact your trainer."
        )

    questions = _questions_for_session(s, db)
    time_remaining_seconds = None
    if s.status == "in_progress" and s.time_limit_ends_at:
        remaining = (as_utc(s.time_limit_ends_at) - now).total_seconds()
        time_remaining_seconds = max(0, int(remaining))

    return {
        "session_token": s.session_token,
        "coder_name": s.coder_name,
        "employee_id": s.employee_id,
        "status": s.status,
        "duration_minutes": s.duration_minutes,
        "expires_at": s.expires_at.isoformat(),
        "started_at": s.started_at.isoformat() if s.started_at else None,
        "time_limit_ends_at": s.time_limit_ends_at.isoformat() if s.time_limit_ends_at else None,
        "time_remaining_seconds": time_remaining_seconds,
        "total_questions": len(questions),
    }


# ── POST /take/{token}/start ──────────────────────────────────────────────────

@router.post("/take/{token}/start")
def start_session(token: str, device: str = Query(default=""), db: Session = Depends(get_db)):
    """
    Start the assessment — sets started_at and time_limit_ends_at.
    Idempotent: if already in_progress, returns current state (resume).
    """
    s = _get_session(token, db)
    now = datetime.now(timezone.utc)

    if s.status == "submitted":
        raise HTTPException(status_code=410, detail="Assessment already submitted.")

    if s.status == "expired" or (s.status == "pending" and now > as_utc(s.expires_at)):
        raise HTTPException(status_code=410, detail="Session expired — cannot start.")

    _claim(s, device, now)
    if s.status == "pending":
        from datetime import timedelta
        s.status = "in_progress"
        s.started_at = now
        s.time_limit_ends_at = now + timedelta(minutes=s.duration_minutes)
    db.commit()

    questions = _questions_for_session(s, db)

    # Load saved answers for resume
    saved = db.query(AssessmentResponse).filter(
        AssessmentResponse.session_id == s.id
    ).all()
    saved_answers = {r.question_index: r.selected_answer for r in saved}

    time_remaining = max(0, int((as_utc(s.time_limit_ends_at) - now).total_seconds()))

    return {
        "session_token": s.session_token,
        "coder_name": s.coder_name,
        "status": s.status,
        "time_remaining_seconds": time_remaining,
        "time_limit_ends_at": s.time_limit_ends_at.isoformat(),
        "questions": _strip_answers(questions),
        "saved_answers": saved_answers,
    }


# ── POST /take/{token}/answer ─────────────────────────────────────────────────

class AnswerPayload(BaseModel):
    question_index: int
    question_id: str
    selected_answer: Optional[str] = None  # None = clear answer
    device: str = ""


@router.post("/take/{token}/answer")
def save_answer(token: str, payload: AnswerPayload, db: Session = Depends(get_db)):
    """Auto-save a single answer. Upserts so resume always reflects latest state."""
    s = _get_session(token, db)
    now = datetime.now(timezone.utc)

    if s.status != "in_progress":
        raise HTTPException(status_code=400, detail="Session is not in progress.")

    # Enforce time limit
    if s.time_limit_ends_at and now > as_utc(s.time_limit_ends_at):
        raise HTTPException(status_code=410, detail="Time limit exceeded. Assessment will be auto-submitted.")
    _claim(s, payload.device, now)

    existing = db.query(AssessmentResponse).filter(
        AssessmentResponse.session_id == s.id,
        AssessmentResponse.question_index == payload.question_index,
    ).first()

    if existing:
        existing.selected_answer = payload.selected_answer
        existing.answered_at = now
    else:
        db.add(AssessmentResponse(
            session_id=s.id,
            question_index=payload.question_index,
            question_id=payload.question_id,
            selected_answer=payload.selected_answer,
            answered_at=now,
        ))

    s.last_saved_at = now
    db.commit()
    return {"saved": True, "question_index": payload.question_index}


# ── POST /take/{token}/submit ─────────────────────────────────────────────────

class SubmitPayload(BaseModel):
    auto_submitted: bool = False
    device: str = ""


@router.post("/take/{token}/submit")
def submit_session(token: str, payload: SubmitPayload, db: Session = Depends(get_db)):
    """
    Final submission — compute scores, mark session submitted.
    Called by coder on manual submit OR by frontend timer on auto-submit.
    """
    s = _get_session(token, db)
    now = datetime.now(timezone.utc)

    if s.status == "submitted":
        raise HTTPException(status_code=409, detail="Already submitted.")

    if s.status != "in_progress":
        raise HTTPException(status_code=400, detail="Session is not in progress.")
    _claim(s, payload.device, now)

    # Shared with the overdue sweep so both paths score identically.
    score_session(s, db, _questions_for_session(s, db))

    s.status = "submitted"
    s.submitted_at = now
    s.auto_submitted = payload.auto_submitted
    db.commit()

    result = _coder_score(s, db)
    return {
        "submitted": True,
        "auto_submitted": payload.auto_submitted,
        "result": result,
        "message": ("Your responses have been recorded."
                    if result else
                    "Your responses have been recorded. Your trainer will share your results."),
    }
