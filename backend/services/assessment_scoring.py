"""
Scoring and finalisation for assessment sessions.

Finalisation used to live only in the coder-facing submit endpoint, which meant
it happened only if the coder's browser was open to trigger it. A coder who
closed the laptop, lost the network, or simply walked away left an in_progress
session that the trainer's list *displayed* as "auto_submitted" while it was
never scored: no AssessmentResult row, a null score, and an attempt missing
from every analytic and report.

The scoring itself lives here so both paths — the coder pressing Submit and the
server sweeping up sessions whose time ran out — produce identical rows.
"""
import json
from typing import List, Optional

from sqlalchemy.orm import Session

from models import (
    AssessmentSession, AssessmentResponse, AssessmentResult,
    GeneratedAssessmentStudent,
)
from services.timeutil import as_utc, utc_now

# The bar a paper with no pass_threshold of its own is judged against. One
# home, because the drill-down, the exports and a re-key's pass/fail count must
# all judge the same paper the same way.
DEFAULT_PASS_THRESHOLD = 90.0


def questions_for_session(session: AssessmentSession, db: Session) -> list:
    """This coder's dedicated question set, as served."""
    slot = None
    if session.student_slot_id:
        slot = db.query(GeneratedAssessmentStudent).filter(
            GeneratedAssessmentStudent.id == session.student_slot_id
        ).first()
    if not slot:
        slot = db.query(GeneratedAssessmentStudent).filter(
            GeneratedAssessmentStudent.assessment_id == session.assessment_id
        ).first()
    if not slot:
        return []
    qs = slot.questions_json
    return json.loads(qs) if isinstance(qs, str) else (qs or [])


def answered(response: AssessmentResponse) -> bool:
    """
    Whether this question was attempted at all.

    is_correct is NULL for a question the coder never answered, which is a
    different thing from answering it wrongly — it must not be counted in an
    accuracy denominator. A trainer can still correct such a response, so an
    override makes it count.
    """
    if getattr(response, "voided", False):
        # A voided question counts for no one, so it is not "attempted" for any
        # figure — every accuracy reader gates on this function, which is how a
        # void reaches them all at once rather than reader by reader.
        return False
    return response.is_correct is not None or response.override_is_correct is not None


def is_voided(question: dict) -> bool:
    """Whether a frozen paper question has been voided for its assessment."""
    return bool(question.get("voided"))


def scored_total(questions: list) -> int:
    """How many questions on a paper count towards its score."""
    return sum(1 for q in questions if not is_voided(q))


def effective_correct(response: AssessmentResponse) -> bool:
    """
    Whether this answer counts as right — the trainer's verdict where one
    exists, otherwise the auto-grader's.

    Tri-state on purpose: override_is_correct is NULL when untouched, so an
    override TO False is distinguishable from never having been corrected. The
    original is_correct is never rewritten, which is what makes the correction
    auditable rather than a silent edit of history.
    """
    if response.override_is_correct is not None:
        return bool(response.override_is_correct)
    return bool(response.is_correct)


def rescore_session(session: AssessmentSession, db: Session) -> Optional[AssessmentResult]:
    """
    Recompute a submitted session's result from its responses, honouring
    overrides. Used after a trainer corrects an answer, so the score on screen
    moves at once rather than at some later recalculation nobody triggers.
    """
    result = db.query(AssessmentResult).filter(
        AssessmentResult.session_id == session.id
    ).first()
    if not result:
        return None

    responses = db.query(AssessmentResponse).filter(
        AssessmentResponse.session_id == session.id
    ).all()
    apply_score(result, responses, questions_for_session(session, db))
    return result


def apply_score(result: AssessmentResult, responses: list, questions: list) -> None:
    """
    Write a result's correct count, total and score from responses already in
    hand. Split out so a change touching every coder at once (a key corrected
    for a whole assessment) can load everything in a few queries and score in
    memory, rather than paying three round trips per coder.
    """
    correct = sum(1 for r in responses if not r.voided and effective_correct(r))
    result.correct_count = correct
    # total_questions comes from the paper, not the answer count: a question the
    # coder never reached still counts against them. A voided question counts
    # for nobody, answered or not, so it leaves the total too.
    total = scored_total(questions) if questions else (result.total_questions or len(responses))
    result.total_questions = total
    result.score_pct = round((correct / total) * 100, 1) if total else 0.0


def score_session(session: AssessmentSession, db: Session, questions: Optional[list] = None):
    """
    Grade the saved responses and return (result, correct, total).
    Does not commit — the caller owns the transaction.
    """
    if questions is None:
        questions = questions_for_session(session, db)

    q_map = {q["question_id"]: q["correct_answer"] for q in questions}
    voided = {q["question_id"] for q in questions if is_voided(q)}

    responses = db.query(AssessmentResponse).filter(
        AssessmentResponse.session_id == session.id
    ).all()

    correct = 0
    for r in responses:
        expected = q_map.get(r.question_id)
        r.is_correct = (r.selected_answer == expected) if r.selected_answer and expected else False
        # Voided while this coder was still sitting the paper.
        r.voided = r.question_id in voided
        if r.is_correct and not r.voided:
            correct += 1

    total = scored_total(questions)
    now = utc_now()
    started = as_utc(session.started_at)

    result = AssessmentResult(
        session_id=session.id,
        total_questions=total,
        correct_count=correct,
        score_pct=round((correct / total) * 100, 1) if total > 0 else 0.0,
        time_taken_seconds=int((now - started).total_seconds()) if started else None,
    )
    db.add(result)
    return result, correct, total


def finalise_overdue_sessions(db: Session, assessment_id: Optional[int] = None) -> List[int]:
    """
    Score and close every in_progress session whose time limit has passed.

    Idempotent and safe to call from a read path: a session already submitted is
    skipped, so repeated calls converge. Returns the session IDs it closed.

    A session's clock ends when time_limit_ends_at passes, whether or not anyone
    is watching. Deciding that at read time is what keeps a trainer's list, the
    analytics, and the PDF reports telling the same story.
    """
    now = utc_now()
    q = db.query(AssessmentSession).filter(
        AssessmentSession.status == "in_progress",
        AssessmentSession.time_limit_ends_at.isnot(None),
    )
    if assessment_id is not None:
        q = q.filter(AssessmentSession.assessment_id == assessment_id)

    closed: List[int] = []
    for s in q.all():
        if now <= as_utc(s.time_limit_ends_at):
            continue
        already = db.query(AssessmentResult).filter(
            AssessmentResult.session_id == s.id
        ).first()
        if not already:
            score_session(s, db)
        s.status = "submitted"
        # The clock, not the coder, ended this one — record when it actually ran out.
        s.submitted_at = as_utc(s.time_limit_ends_at)
        s.auto_submitted = True
        closed.append(s.id)

    # A pending session whose start window lapsed is the other half of the same
    # fact, and it had no home at all: nothing ever wrote "expired" to the
    # status column, so the Sessions screen computed it for display and every
    # other reader — analytics included — saw a session that was still
    # "pending" eight months later. Completion rate counted it as merely not
    # done yet, forever, with no way to tell that from a coder who never came.
    #
    # Nothing to score: they never answered a question, so no result is written.
    lapsed = db.query(AssessmentSession).filter(
        AssessmentSession.status == "pending",
        AssessmentSession.expires_at.isnot(None),
    )
    if assessment_id is not None:
        lapsed = lapsed.filter(AssessmentSession.assessment_id == assessment_id)
    for s in lapsed.all():
        if now > as_utc(s.expires_at):
            s.status = "expired"
            closed.append(s.id)

    if closed:
        db.commit()
    return closed
