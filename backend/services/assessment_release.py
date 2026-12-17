"""
What a coder may see of their own assessment once they have submitted.

Two ways a trainer releases results, and this module is the one reader of
both, so the take screen, the submit response and the trainer's Sessions tab
cannot disagree:

* "Release results on submit" (GeneratedAssessment.show_results_to_coder),
  chosen when the paper is generated: each coder sees theirs on submitting.
* "Release results" pressed later on the Sessions tab
  (GeneratedAssessment.results_released_at): everyone who has submitted sees
  theirs, and anyone submitting afterwards sees theirs on submitting. It never
  waits for the whole batch — absentees must not hold everyone else back.

Released, a coder sees their score and a review of the questions they got
wrong: the question, its topic, what they answered and the correct answer.
Questions they got right are counted, not listed.

The score stays visible for good, as it always has: it carries no answers.
The review names the correct answer, and papers are reused, so it is open for
REVIEW_DAYS from when it became visible to that coder (their submission, or
the release if that came later) — the same window PracticeLab and Auditor
codes have. Withdrawing hides both at once.
"""
from datetime import datetime, timedelta
from typing import List, Optional

from services.assessment_scoring import effective_correct, is_voided
from services.session_view_window import VIEW_DAYS
from services.timeutil import as_utc, utc_now

REVIEW_DAYS = VIEW_DAYS

SUBMITTED = ("submitted", "auto_submitted")


def visible_from(paper, session) -> Optional[datetime]:
    """When this coder's result became visible to them, or None if it is not."""
    if paper is None or session is None or session.status not in SUBMITTED:
        return None
    submitted = as_utc(session.submitted_at)
    if paper.show_results_to_coder:
        return submitted
    released = as_utc(getattr(paper, "results_released_at", None))
    if released is None:
        return None
    if submitted is None:
        return released
    return max(submitted, released)


def review_until(paper, session) -> Optional[datetime]:
    """When the wrong-answer review stops showing, or None if never shown."""
    start = visible_from(paper, session)
    return None if start is None else start + timedelta(days=REVIEW_DAYS)


def review_open(paper, session, now: Optional[datetime] = None) -> bool:
    end = review_until(paper, session)
    return end is not None and (now or utc_now()) < end


def _option_text(q: dict, letter: Optional[str]) -> Optional[str]:
    if not letter:
        return None
    return q.get(f"option_{letter.lower()}") or None


def wrong_answers(questions: List[dict], responses) -> List[dict]:
    """
    The questions this coder got wrong, in the order they sat them.

    Options are shuffled per coder, so answers are given as TEXT from the
    coder's own paper, never as a letter. A voided question counts for no one
    and is left out; a trainer's override and a re-key both apply, so the
    coder sees the key as it stands now, not as it stood at the buzzer.
    An unanswered question is listed: it cost them the mark just the same.
    """
    by_index = {r.question_index: r for r in responses}
    out = []
    for i, q in enumerate(questions):
        if is_voided(q):
            continue
        r = by_index.get(i)
        if r is not None and effective_correct(r):
            continue
        out.append({
            "number": i + 1,
            "question_text": q.get("question_text", ""),
            "topic": q.get("topic") or None,
            "your_answer": _option_text(q, r.selected_answer if r else None),
            "correct_answer": _option_text(q, q.get("correct_answer")),
        })
    return out
