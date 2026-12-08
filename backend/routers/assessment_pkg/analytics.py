"""Analytics endpoints for the Assessment module."""
import json
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, Query
from datetime import timedelta
from sqlalchemy import func
from sqlalchemy.orm import Session

from database import get_db
from models import (
    AssessmentSession, AssessmentResponse, AssessmentResult,
    GeneratedAssessment, GeneratedAssessmentStudent,
)
from services.download_headers import content_disposition


router = APIRouter()

# Fallback only — used for assessments generated before the bar became a
# property of the paper. 90 was the hardcoded value; keeping it means existing
# figures do not move underneath anyone.
# Analytics reads the trainer's verdict where one exists, never the raw grader
# result. It used to read resp.is_correct in fourteen places and effective_correct
# in none — so a correction moved the score on Sessions and the result row (which
# rescore_session rewrites) while every breakdown recomputed from responses stayed
# stale. The tab did not lag corrections uniformly; it disagreed with ITSELF,
# headline against breakdown, which is the version that destroys trust in a number.
from services.assessment_scoring import answered, effective_correct, is_voided, DEFAULT_PASS_THRESHOLD
from services.assessment_tni import (
    build_tni, canonical_topics, question_signal, signal_key, topic_key, GREEN_AT, AMBER_AT,
)
# A pass RATE is the share of a cohort who passed; a pass THRESHOLD is the score
# one paper must reach. Judging a 78% pass rate against the 90 score bar reads
# the cohort as failing when it is doing fine. Mirrors PASS_RATE_TARGET in the
# analytics helpers so the screen and the PDFs agree.
PASS_RATE_TARGET = 70.0
PASS_THRESHOLD = DEFAULT_PASS_THRESHOLD          # legacy alias


class AFilters:
    """
    The window a trainer is looking through: a date range, a batch and a
    specialty.

    A paper carries a specialty MIX — a 50/50 IP-DRG and E&M assessment is not
    "an IP-DRG assessment" — so the specialty filter works at two levels and
    never at the paper's score:
      * sessions: only those whose own paper carried a question of it (so
        completion and head counts describe the people who were tested on it);
      * answers: only that specialty's answers count toward any accuracy.
    Pass rate and paper score belong to the whole paper, so with a specialty
    set they are withheld (None) rather than shown as if they were about it
    (user, 2026-12).
    """

    def __init__(self, date_from: Optional[str] = None, date_to: Optional[str] = None,
                 batch_name: Optional[str] = None, specialty: Optional[str] = None):
        self.date_from = date_from
        self.date_to = date_to
        self.batch_name = batch_name
        self.specialty = (specialty or "").strip() or None

    @property
    def active(self) -> bool:
        return bool(self.date_from or self.date_to or self.batch_name or self.specialty)

    def keeps(self, specialty: Optional[str]) -> bool:
        """Does an answer/question of this specialty count in this window?"""
        return not self.specialty or (specialty or "Unknown") == self.specialty

    def without_specialty(self) -> "AFilters":
        return AFilters(self.date_from, self.date_to, self.batch_name)


def filters(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    batch_name: Optional[str] = None,
    specialty: Optional[str] = None,
) -> AFilters:
    """FastAPI dependency — one filter contract for every analytics endpoint."""
    return AFilters(date_from, date_to, batch_name, specialty)


def q_specialty(q: dict) -> str:
    """A served question's specialty, the way every reader here spells a blank."""
    return q.get("specialty", "") or "Unknown"


def assessments_carrying(db: Session, specialty: str) -> set:
    """
    Ids of the assessments where at least one paper carried the specialty.
    The text match only narrows which papers are read; each candidate is then
    confirmed by parsing, stopping at its first paper that carries it.
    """
    from sqlalchemy import Text, cast
    like = "%" + specialty.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    rows = (db.query(GeneratedAssessmentStudent.assessment_id, GeneratedAssessmentStudent.questions_json)
            .filter(cast(GeneratedAssessmentStudent.questions_json, Text).like(like, escape="\\"))
            .yield_per(200))
    out: set = set()
    for aid, raw in rows:
        if aid not in out and any(q_specialty(q) == specialty for q in _parse_questions(raw)):
            out.add(aid)
    return out


def sessions_carrying(db: Session, session_rows, specialty: str) -> List[int]:
    """
    Ids of the sessions whose own paper carried at least one question of the
    specialty. `session_rows` are (id, student_slot_id, assessment_id). A
    session with no slot falls back to its assessment's papers, as the
    response meta does.
    """
    rows = list(session_rows)
    slot_ids = {r[1] for r in rows if r[1]}
    no_slot_aids = {r[2] for r in rows if not r[1]}
    has_slot: set = set()
    has_aid: set = set()
    if slot_ids:
        for sid, raw in (db.query(GeneratedAssessmentStudent.id, GeneratedAssessmentStudent.questions_json)
                         .filter(GeneratedAssessmentStudent.id.in_(slot_ids)).all()):
            if any(q_specialty(q) == specialty for q in _parse_questions(raw)):
                has_slot.add(sid)
    if no_slot_aids:
        for aid, raw in (db.query(GeneratedAssessmentStudent.assessment_id,
                                  GeneratedAssessmentStudent.questions_json)
                         .filter(GeneratedAssessmentStudent.assessment_id.in_(no_slot_aids)).all()):
            if aid not in has_aid and any(q_specialty(q) == specialty for q in _parse_questions(raw)):
                has_aid.add(aid)
    return [r[0] for r in rows if (r[1] in has_slot if r[1] else r[2] in has_aid)]


def _session_q(db: Session, f: AFilters):
    """
    A filtered AssessmentSession query.

    Every analytics endpoint starts here rather than loading the table. The
    overview used to do `db.query(AssessmentSession).all()` and
    `db.query(AssessmentResult).all()`, pulling every session and every result
    into Python to filter them with list comprehensions — no date bound at all.
    That is fine on a few hundred rows and fatal on a year of them, and it is
    why the filters had to be pushed into SQL rather than added on top.
    """
    from datetime import date as date_cls, datetime as dt_cls, timezone

    q = db.query(AssessmentSession)

    if f.batch_name:
        ids = [a.id for a in db.query(GeneratedAssessment.id).filter(
            GeneratedAssessment.batch_name.is_(None) if f.batch_name == "Ungrouped"
            else GeneratedAssessment.batch_name == f.batch_name
        ).all()]
        q = q.filter(AssessmentSession.assessment_id.in_(ids or [-1]))

    # Dated by submission where there is one, falling back to when the session
    # was issued. Filtering on submitted_at alone would drop every pending,
    # expired and abandoned session — precisely the rows completion rate and
    # abandonment exist to count, so the metric would have reported 100%
    # completion for any window.
    when = func.coalesce(AssessmentSession.submitted_at, AssessmentSession.created_at)

    if f.date_from:
        try:
            d = date_cls.fromisoformat(f.date_from)
            q = q.filter(when >= dt_cls(d.year, d.month, d.day, tzinfo=timezone.utc))
        except ValueError:
            pass
    if f.date_to:
        try:
            d = date_cls.fromisoformat(f.date_to)
            # Inclusive of the end date: a trainer picking 1–31 March means all
            # of the 31st, not up to its opening instant.
            q = q.filter(when < dt_cls(d.year, d.month, d.day, tzinfo=timezone.utc) + timedelta(days=1))
        except ValueError:
            pass
    if f.specialty:
        ids = sessions_carrying(db, q.with_entities(
            AssessmentSession.id, AssessmentSession.student_slot_id, AssessmentSession.assessment_id).all(),
            f.specialty)
        q = q.filter(AssessmentSession.id.in_(ids or [-1]))
    return q


def _thresholds(db) -> Dict[int, float]:
    """
    Each assessment's own pass mark, by id.

    A single module constant made every paper share one bar, and nothing on
    screen said what it was. Different assessments legitimately differ — a
    refresher and a certification gate are not the same test.
    """
    rows = db.query(GeneratedAssessment.id, GeneratedAssessment.pass_threshold).all()
    return {r[0]: float(r[1]) if r[1] else DEFAULT_PASS_THRESHOLD for r in rows}


def _passed(result, marks: Dict[int, float], session_assessment: Dict[int, int]) -> bool:
    """Did this result clear ITS OWN assessment's bar."""
    aid = session_assessment.get(result.session_id)
    return result.score_pct >= marks.get(aid, DEFAULT_PASS_THRESHOLD)


def coder_key(session) -> str:
    """
    Coder identity: employee id where present, else the typed name.

    The id was already captured at generation and stored on the session — the
    aggregations simply grouped by name, so one person entered two ways counted
    as two coders.
    """
    return (session.employee_id or "").strip() or session.coder_name.strip()


def batch_label(batch_name: Optional[str]) -> str:
    """
    Display label for free-text assessment batches.

    "Ungrouped" is kept for old screens, but an actual batch typed as
    "Ungrouped" must not merge with null batch names internally. Callers that
    need to query the ungrouped bucket use batch_key instead.
    """
    return batch_name if batch_name else "Ungrouped"


def batch_key_value(batch_name: Optional[str]) -> str:
    """Stable key that cannot collide with a real batch named Ungrouped."""
    return f"name:{batch_name}" if batch_name else "__ungrouped__"


def _parse_questions(questions_json: Any) -> List[Dict]:
    """Parse questions_json field into a list of dicts."""
    if isinstance(questions_json, list):
        return questions_json
    if isinstance(questions_json, str):
        try:
            return json.loads(questions_json)
        except Exception:
            return []
    return []


def _score_band(score: float) -> str:
    if score < 50:
        return "0-49"
    elif score < 60:
        return "50-59"
    elif score < 70:
        return "60-69"
    elif score < 80:
        return "70-79"
    elif score < 90:
        return "80-89"
    return "90-100"


@router.get("/analytics/overview")
def analytics_overview(db: Session = Depends(get_db), f: AFilters = Depends(filters)):
    """High-level KPIs across the selected window."""
    all_sessions = _session_q(db, f).all()
    total_sessions = len(all_sessions)
    submitted_sessions = [s for s in all_sessions if s.status == "submitted"]
    expired_sessions = [s for s in all_sessions if s.status == "expired"]
    total_submitted = len(submitted_sessions)

    # Assessments represented in this window — the same meaning whether or not
    # a filter is on. It used to fall back to "every assessment ever generated"
    # when unfiltered, so the headline silently changed definition the moment
    # someone picked a date range, and counted papers that no figure beside it
    # described.
    assessment_ids = sorted({s.assessment_id for s in all_sessions})
    total_assessments = len(assessment_ids)

    # Pass rate — each result against its own assessment's bar. Scoped to this
    # window's sessions rather than every result in the table.
    session_ids = [s.id for s in all_sessions]
    results = (db.query(AssessmentResult)
               .filter(AssessmentResult.session_id.in_(session_ids)).all()
               if session_ids else [])
    marks = _thresholds(db)
    # Only the papers on this screen. Judged against every threshold in the
    # database, a filtered view of one batch marked entirely at 90 still warned
    # that pass marks varied — because some unrelated paper from March used 80.
    window_marks = {aid: marks.get(aid, DEFAULT_PASS_THRESHOLD) for aid in assessment_ids}
    sess_assessment = {s.id: s.assessment_id for s in all_sessions}
    passed = sum(1 for r in results if _passed(r, marks, sess_assessment))
    overall_pass_rate = round(passed / len(results) * 100, 1) if results else 0.0
    avg_score = round(sum(r.score_pct for r in results) / len(results), 1) if results else 0.0

    # With a specialty set, a paper's score and pass are about the whole mixed
    # paper, not this specialty: withheld, and accuracy on its answers stands
    # in their place — overall and per assessment.
    spec_acc = None
    spec_by_assessment: Dict[int, List[int]] = {}
    if f.specialty:
        overall_pass_rate = avg_score = None
        spec_of, _t, sub_ids = _build_response_meta(db, f)
        c = t = 0
        for resp in (db.query(AssessmentResponse)
                     .filter(AssessmentResponse.session_id.in_(sub_ids or [-1])).all()):
            if not answered(resp) or not f.keeps(spec_of(resp)):
                continue
            ok = int(bool(effective_correct(resp)))
            c, t = c + ok, t + 1
            pa = spec_by_assessment.setdefault(sess_assessment.get(resp.session_id), [0, 0])
            pa[0] += ok
            pa[1] += 1
        spec_acc = {"correct": c, "total": t, "accuracy_pct": round(c / t * 100, 1) if t else None}

    # Completion rate — submitted out of every session issued in this window,
    # which now includes the lapsed ones as their own status rather than as
    # perpetual "pending".
    completion_rate = round(total_submitted / total_sessions * 100, 1) if total_sessions else 0.0

    auto_submitted_count = sum(1 for s in submitted_sessions if s.auto_submitted)
    auto_submit_rate = round(auto_submitted_count / total_submitted * 100, 1) if total_submitted else 0.0

    # Top 3 specialties by submission count — derive from questions_json of student slots
    # For submitted sessions, find their student slot
    submitted_session_ids = [s.id for s in submitted_sessions]
    specialty_counts: Dict[str, int] = {}
    if submitted_session_ids:
        # The sessions are already loaded; re-querying them by id fetched the
        # same rows a second time.
        slot_ids = list({s.student_slot_id for s in submitted_sessions if s.student_slot_id})
        if slot_ids:
            slots = (
                db.query(GeneratedAssessmentStudent)
                .filter(GeneratedAssessmentStudent.id.in_(slot_ids))
                .all()
            )
            for slot in slots:
                qs = _parse_questions(slot.questions_json)
                for q in qs:
                    sp = q.get("specialty", "Unknown")
                    specialty_counts[sp] = specialty_counts.get(sp, 0) + 1

    top_specialties = sorted(specialty_counts.items(), key=lambda x: -x[1])[:3]
    if f.specialty:
        top_specialties = []     # one specialty is selected; nothing to rank

    # Per-assessment pass rates for bar chart (last 10 assessments with results
    # IN THIS WINDOW — an unscoped list would chart papers the rest of the page
    # has filtered out).
    #
    # Papers WITH results are selected first, then the ten most recent of
    # those. Taking the ten newest and dropping the unscored afterwards meant a
    # run of freshly generated papers nobody had sat yet could push every
    # scored paper off the chart — it would quietly draw four bars, or none,
    # while the data existed the whole time.
    scored_ids = {s.assessment_id for s in all_sessions
                  if s.status == "submitted" and s.result}
    recent_q = db.query(GeneratedAssessment).filter(
        GeneratedAssessment.id.in_(scored_ids or [-1]))
    if f.active:
        recent_q = recent_q.filter(GeneratedAssessment.id.in_(assessment_ids or [-1]))
    assessments = (
        recent_q
        # Id breaks the tie. Papers generated in the same second sort
        # arbitrarily on the timestamp alone, so which ten appeared could
        # change between two identical requests.
        .order_by(GeneratedAssessment.generated_at.desc(),
                  GeneratedAssessment.id.desc())
        .limit(10)
        .all()
    )
    per_assessment = []
    for a in reversed(assessments):
        a_sessions = [s for s in all_sessions if s.assessment_id == a.id and s.status == "submitted"]
        a_results = [s.result for s in a_sessions if s.result]
        if not a_results:      # belt and braces; the query already excludes these
            continue
        a_passed = sum(1 for r in a_results if r.score_pct >= marks.get(a.id, DEFAULT_PASS_THRESHOLD))
        row = {
            "assessment_id": a.id,
            "assessment_name": a.assessment_name,
            "pass_rate": round(a_passed / len(a_results) * 100, 1),
            "submitted_count": len(a_results),
        }
        if f.specialty:
            c, t = spec_by_assessment.get(a.id, [0, 0])
            if not t:
                continue
            row.update(pass_rate=None, correct=c, total=t, accuracy_pct=round(c / t * 100, 1))
        per_assessment.append(row)

    # Unique coders assessed
    unique_coders = len({coder_key(s) for s in submitted_sessions})

    return {
        "total_assessments": total_assessments,
        "total_sessions": total_sessions,
        "total_submitted": total_submitted,
        "unique_coders_assessed": unique_coders,
        "overall_pass_rate": overall_pass_rate,
        # A pass rate is not readable without its bar, and the bars can differ
        # per assessment — say so rather than implying one number governs all.
        "default_pass_threshold": DEFAULT_PASS_THRESHOLD,
        "pass_thresholds_vary": len(set(window_marks.values())) > 1,
        # Denominators, so each percentage says what it is made of. A rate
        # without its counts is a number nobody can act on.
        "expired_sessions": len(expired_sessions),
        "auto_submitted_count": auto_submitted_count,
        "avg_score": avg_score,
        "completion_rate": completion_rate,
        "auto_submit_rate": auto_submit_rate,
        "top_specialties": [{"specialty": s, "count": c} for s, c in top_specialties],
        "per_assessment_pass_rates": per_assessment,
        "specialty": f.specialty,
        "specialty_accuracy": spec_acc,
    }


@router.get("/analytics/assessment/{assessment_id}")
def analytics_by_assessment(assessment_id: int, db: Session = Depends(get_db)):
    """Drill-down for a single assessment."""
    assessment = db.query(GeneratedAssessment).filter(
        GeneratedAssessment.id == assessment_id
    ).first()
    if not assessment:
        raise HTTPException(status_code=404, detail="Assessment not found")

    # Metadata from first student slot
    first_slot = db.query(GeneratedAssessmentStudent).filter(
        GeneratedAssessmentStudent.assessment_id == assessment_id
    ).first()
    questions_per_student = 0
    if first_slot:
        qs = _parse_questions(first_slot.questions_json)
        questions_per_student = len(qs)

    # All sessions for this assessment
    sessions = (
        db.query(AssessmentSession)
        .filter(AssessmentSession.assessment_id == assessment_id)
        .all()
    )
    submitted_sessions = [s for s in sessions if s.status == "submitted"]
    total_sessions = len(sessions)
    total_submitted = len(submitted_sessions)
    status_counts = {
        "pending": sum(1 for s in sessions if s.status == "pending"),
        "in_progress": sum(1 for s in sessions if s.status == "in_progress"),
        "submitted": total_submitted,
        "expired": sum(1 for s in sessions if s.status == "expired"),
    }

    # Completion / auto-submit
    completion_rate = round(total_submitted / total_sessions * 100, 1) if total_sessions else 0.0
    auto_submitted_count = sum(1 for s in submitted_sessions if s.auto_submitted)
    auto_submit_rate = round(auto_submitted_count / total_submitted * 100, 1) if total_submitted else 0.0

    # Per-coder table. One assessment, so one bar for the whole view.
    mark = float(assessment.pass_threshold) if assessment.pass_threshold else DEFAULT_PASS_THRESHOLD
    coder_rows: List[Dict] = []
    results_list: List[float] = []
    for s in submitted_sessions:
        r = s.result
        if r:
            results_list.append(r.score_pct)
            coder_rows.append({
                "coder_name": s.coder_name,
                "employee_id": s.employee_id,
                "score_pct": round(r.score_pct, 1),
                "correct_count": r.correct_count,
                "total_questions": r.total_questions,
                "time_taken_seconds": r.time_taken_seconds,
                "status": s.status,
                "auto_submitted": s.auto_submitted,
                "pass_fail": "PASS" if r.score_pct >= mark else "FAIL",
                "submitted_at": r.submitted_at.isoformat() if r.submitted_at else None,
            })
    coder_rows.sort(key=lambda x: -x["score_pct"])

    # Stats
    passed_count = sum(1 for sc in results_list if sc >= mark)
    pass_rate = round(passed_count / len(results_list) * 100, 1) if results_list else 0.0
    avg_score = round(sum(results_list) / len(results_list), 1) if results_list else 0.0
    min_score = round(min(results_list), 1) if results_list else 0.0
    max_score = round(max(results_list), 1) if results_list else 0.0

    # Score distribution
    bands = {"0-49": 0, "50-59": 0, "60-69": 0, "70-79": 0, "80-89": 0, "90-100": 0}
    for sc in results_list:
        bands[_score_band(sc)] += 1
    score_distribution = [{"band": k, "count": v} for k, v in bands.items()]

    # Build question accuracy map
    # question_id -> {correct: int, total: int, topic: str, difficulty: str, question_text: str}
    q_meta: Dict[str, Dict] = {}

    # Gather question metadata from all student slots of this assessment
    all_slots = db.query(GeneratedAssessmentStudent).filter(
        GeneratedAssessmentStudent.assessment_id == assessment_id
    ).all()
    for slot in all_slots:
        qs = _parse_questions(slot.questions_json)
        for q in qs:
            qid = q.get("question_id", "")
            if qid and qid not in q_meta:
                q_meta[qid] = {
                    "question_id": qid,
                    "question_text": q.get("question_text", ""),
                    "topic": q.get("topic", "Unknown"),
                    "difficulty": q.get("difficulty", "Unknown"),
                    "voided": is_voided(q),
                    "key_corrected": bool(q.get("rekey_history")),
                    "correct": 0,
                    "total": 0,
                }

    # Aggregate responses
    submitted_session_ids = [s.id for s in submitted_sessions]
    if submitted_session_ids:
        responses = (
            db.query(AssessmentResponse)
            .filter(AssessmentResponse.session_id.in_(submitted_session_ids))
            .all()
        )
        for resp in responses:
            qid = resp.question_id
            if qid not in q_meta:
                q_meta[qid] = {
                    "question_id": qid,
                    "question_text": "",
                    "topic": "Unknown",
                    "difficulty": "Unknown",
                    "correct": 0,
                    "total": 0,
                }
            if answered(resp):
                q_meta[qid]["total"] += 1
                if effective_correct(resp):
                    q_meta[qid]["correct"] += 1

    question_accuracy = []
    for qid, d in q_meta.items():
        acc = round(d["correct"] / d["total"] * 100, 1) if d["total"] > 0 else None
        question_accuracy.append({
            "question_id": qid,
            "question_text": d["question_text"],
            "topic": d["topic"],
            "difficulty": d["difficulty"],
            "accuracy_pct": acc,
            "correct": d["correct"],
            "total": d["total"],
            "voided": d.get("voided", False),
            "key_corrected": d.get("key_corrected", False),
        })
    # Sort most-missed first (None accuracy = no responses = put last; voided last of all)
    question_accuracy.sort(key=lambda x: (x["voided"], x["accuracy_pct"] is None, x["accuracy_pct"] if x["accuracy_pct"] is not None else 999))
    # A voided question counts for no one, so it is listed but kept out of
    # the topic and difficulty figures below.
    scored_questions = [q for q in question_accuracy if not q["voided"]]

    # Topic breakdown
    canon = canonical_topics(q.get("topic") for q in question_accuracy)
    for q in question_accuracy:
        q["topic"] = canon.get(q.get("topic") or "", q.get("topic"))
    topic_map: Dict[str, Dict] = {}
    for q in scored_questions:
        t = q["topic"]
        if t not in topic_map:
            topic_map[t] = {"accuracies": [], "count": 0, "correct": 0, "total": 0}
        topic_map[t]["count"] += 1
        topic_map[t]["correct"] += q["correct"]
        topic_map[t]["total"] += q["total"]
        if q["accuracy_pct"] is not None:
            topic_map[t]["accuracies"].append(q["accuracy_pct"])
    topic_breakdown = sorted([
        {
            "topic": t,
            "question_count": d["count"],
            "avg_accuracy": round(d["correct"] / d["total"] * 100, 1) if d["total"] else None,
            "question_avg_accuracy": round(sum(d["accuracies"]) / len(d["accuracies"]), 1) if d["accuracies"] else None,
            "correct": d["correct"],
            "total": d["total"],
        }
        for t, d in topic_map.items()
    ], key=lambda x: (x["avg_accuracy"] is None, x["avg_accuracy"] if x["avg_accuracy"] is not None else 999))

    # Difficulty calibration
    difficulty_expected = {"Easy": 85.0, "Medium": 70.0, "Hard": 55.0}
    diff_map: Dict[str, Dict] = {}
    for q in scored_questions:
        d = q["difficulty"]
        diff_map.setdefault(d, {"accuracies": [], "count": 0, "correct": 0, "total": 0})
        diff_map[d]["count"] += 1
        diff_map[d]["correct"] += q["correct"]
        diff_map[d]["total"] += q["total"]
        if q["accuracy_pct"] is not None:
            diff_map[d]["accuracies"].append(q["accuracy_pct"])
    difficulty_calibration = []
    for diff, expected in difficulty_expected.items():
        d = diff_map.get(diff, {"accuracies": [], "count": 0, "correct": 0, "total": 0})
        actual = round(d["correct"] / d["total"] * 100, 1) if d["total"] else None
        difficulty_calibration.append({
            "difficulty": diff,
            "expected_accuracy": expected,
            "actual_accuracy": actual,
            "question_avg_accuracy": round(sum(d["accuracies"]) / len(d["accuracies"]), 1) if d["accuracies"] else None,
            "question_count": d["count"],
            "correct": d["correct"],
            "total": d["total"],
        })

    # Duration from sessions
    duration_minutes = sessions[0].duration_minutes if sessions else None

    return {
        "assessment_id": assessment_id,
        "assessment_name": assessment.assessment_name,
        "generated_by": assessment.generated_by,
        "generated_at": assessment.generated_at.isoformat() if assessment.generated_at else None,
        "total_questions": questions_per_student,
        "duration_minutes": duration_minutes,
        "total_sessions": total_sessions,
        "total_submitted": total_submitted,
        "status_counts": status_counts,
        "auto_submitted_count": auto_submitted_count,
        "completion_rate": completion_rate,
        "auto_submit_rate": auto_submit_rate,
        "pass_rate": pass_rate,
        "passed_count": passed_count,
        # The bar this paper was judged against. A pass rate cannot be read
        # without it, and the UI was assuming a fixed 90.
        "pass_threshold": mark,
        "avg_score": avg_score,
        "min_score": min_score,
        "max_score": max_score,
        "score_distribution": score_distribution,
        "coder_rows": coder_rows,
        "question_accuracy": question_accuracy,
        "topic_breakdown": topic_breakdown,
        "difficulty_calibration": difficulty_calibration,
    }


@router.get("/analytics/coder")
def analytics_coder(
    coder_name: Optional[str] = None,
    employee_id: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    exclude_session_ids: Optional[str] = None,
    batch_name: Optional[str] = None,
    db: Session = Depends(get_db),
):
    """All submitted sessions for a coder across all assessments.

    date_from / date_to: ISO date strings (YYYY-MM-DD) — filter by submitted_at.
    exclude_session_ids: comma-separated session IDs to exclude from aggregation.
    batch_name: restrict to one batch. Without it this is a career history, which
        is right for a coder's own report and wrong for cohort evidence — a batch
        ZIP that carries every coder's whole past cannot be read as that batch's
        result. Pass "Ungrouped" for assessments with no batch.
    """
    from datetime import date as date_cls
    if not coder_name and not employee_id:
        raise HTTPException(status_code=400, detail="coder_name or employee_id is required")

    q = db.query(AssessmentSession).filter(AssessmentSession.status == "submitted")
    if coder_name:
        q = q.filter(AssessmentSession.coder_name == coder_name)
    if employee_id:
        q = q.filter(AssessmentSession.employee_id == employee_id)
    if batch_name:
        ids = [a.id for a in db.query(GeneratedAssessment).filter(
            GeneratedAssessment.batch_name.is_(None) if batch_name == "Ungrouped"
            else GeneratedAssessment.batch_name == batch_name
        ).all()]
        q = q.filter(AssessmentSession.assessment_id.in_(ids or [-1]))
    if date_from:
        try:
            dt_from = date_cls.fromisoformat(date_from)
            from datetime import datetime as dt_cls, timezone
            q = q.filter(AssessmentSession.submitted_at >= dt_cls(dt_from.year, dt_from.month, dt_from.day, tzinfo=timezone.utc))
        except ValueError:
            pass
    if date_to:
        try:
            dt_to = date_cls.fromisoformat(date_to)
            from datetime import datetime as dt_cls, timezone, timedelta
            q = q.filter(AssessmentSession.submitted_at < dt_cls(dt_to.year, dt_to.month, dt_to.day, tzinfo=timezone.utc) + timedelta(days=1))
        except ValueError:
            pass
    sessions = q.order_by(AssessmentSession.submitted_at.asc()).all()

    # Apply client-side session exclusion after DB fetch
    if exclude_session_ids:
        excl = set()
        for part in exclude_session_ids.split(","):
            part = part.strip()
            if part.isdigit():
                excl.add(int(part))
        sessions = [s for s in sessions if s.id not in excl]

    if not sessions:
        return None

    employee_ids = sorted({s.employee_id for s in sessions if s.employee_id})
    coder_names = sorted({s.coder_name for s in sessions if s.coder_name})

    # Per-session history. A coder's assessments can carry different bars, so
    # each row is judged against its own paper rather than one global mark.
    ch_marks = _thresholds(db)
    session_history: List[Dict] = []
    scores: List[float] = []
    times: List[int] = []
    for s in sessions:
        r = s.result
        if not r:
            continue
        a = db.query(GeneratedAssessment).filter(GeneratedAssessment.id == s.assessment_id).first()
        score = round(r.score_pct, 1)
        scores.append(score)
        if r.time_taken_seconds:
            times.append(r.time_taken_seconds)
        session_history.append({
            "session_id": s.id,
            "assessment_id": s.assessment_id,
            "assessment_name": a.assessment_name if a else "Unknown",
            "score_pct": score,
            "correct_count": r.correct_count,
            "total_questions": r.total_questions,
            "time_taken_seconds": r.time_taken_seconds,
            "submitted_at": r.submitted_at.isoformat() if r.submitted_at else None,
            # The bar this particular paper set. Rows in one coder's history can
            # carry different bars, so colouring them all against one is wrong.
            "pass_threshold": ch_marks.get(s.assessment_id, DEFAULT_PASS_THRESHOLD),
            "pass_fail": ("PASS" if score >= ch_marks.get(s.assessment_id, DEFAULT_PASS_THRESHOLD)
                          else "FAIL"),
            "auto_submitted": s.auto_submitted,
        })

    # Summary stats
    total_taken = len(session_history)
    passed_count = sum(1 for sh in session_history if sh["pass_fail"] == "PASS")
    avg_score = round(sum(scores) / len(scores), 1) if scores else 0.0
    pass_rate = round(passed_count / total_taken * 100, 1) if total_taken else 0.0
    best_score = round(max(scores), 1) if scores else 0.0
    worst_score = round(min(scores), 1) if scores else 0.0
    avg_time = round(sum(times) / len(times)) if times else None

    # Topic strength/weakness
    session_ids = [s.id for s in sessions]
    session_map = {s.id: s for s in sessions}
    responses = (
        db.query(AssessmentResponse)
        .filter(AssessmentResponse.session_id.in_(session_ids))
        .all()
    )

    # Build topic map from question metadata
    q_topic: Dict[tuple, str] = {}
    q_difficulty: Dict[tuple, str] = {}
    assessment_ids = list(set(s.assessment_id for s in sessions))
    for aid in assessment_ids:
        slots = db.query(GeneratedAssessmentStudent).filter(
            GeneratedAssessmentStudent.assessment_id == aid
        ).all()
        for slot in slots:
            qs = _parse_questions(slot.questions_json)
            for q_item in qs:
                qid = q_item.get("question_id", "")
                if qid:
                    key = _qkey(aid, qid)
                    q_topic[key] = q_item.get("topic", "Unknown")
                    q_difficulty[key] = q_item.get("difficulty", "Unknown")

    canon = canonical_topics(q_topic.values())
    q_topic = {k: canon.get(v, v) for k, v in q_topic.items()}

    topic_acc: Dict[str, Dict] = {}
    diff_acc: Dict[str, Dict] = {}
    for resp in responses:
        if not answered(resp):
            continue
        sess = session_map.get(resp.session_id)
        key = _qkey(sess.assessment_id, resp.question_id) if sess else (None, resp.question_id)
        topic = q_topic.get(key, "Unknown")
        diff = q_difficulty.get(key, "Unknown")

        topic_acc.setdefault(topic, {"correct": 0, "total": 0})
        topic_acc[topic]["total"] += 1
        if effective_correct(resp):
            topic_acc[topic]["correct"] += 1

        diff_acc.setdefault(diff, {"correct": 0, "total": 0})
        diff_acc[diff]["total"] += 1
        if effective_correct(resp):
            diff_acc[diff]["correct"] += 1

    topic_strength = sorted([
        {
            "topic": t,
            "accuracy_pct": round(d["correct"] / d["total"] * 100, 1) if d["total"] else None,
            "correct": d["correct"],
            "total": d["total"],
        }
        for t, d in topic_acc.items()
    ], key=lambda x: (x["accuracy_pct"] if x["accuracy_pct"] is not None else 999, -x["total"]))

    difficulty_breakdown = []
    for diff in ["Easy", "Medium", "Hard"]:
        d = diff_acc.get(diff, {"correct": 0, "total": 0})
        difficulty_breakdown.append({
            "difficulty": diff,
            "accuracy_pct": round(d["correct"] / d["total"] * 100, 1) if d["total"] else None,
            "correct": d["correct"],
            "total": d["total"],
        })

    # Score trend
    score_trend = [
        {
            "submitted_at": sh["submitted_at"],
            "score_pct": sh["score_pct"],
            "assessment_name": sh["assessment_name"],
        }
        for sh in session_history
        if sh["submitted_at"]
    ]

    return {
        "coder_name": coder_name or (coder_names[0] if len(coder_names) == 1 else "Multiple coders"),
        "employee_id": employee_ids[0] if len(employee_ids) == 1 else None,
        "employee_ids": employee_ids,
        "coder_names": coder_names,
        "ambiguous_identity": bool(not employee_id and len(employee_ids) > 1),
        "total_assessments_taken": total_taken,
        "avg_score": avg_score,
        "pass_rate": pass_rate,
        "passed_count": passed_count,
        "best_score": best_score,
        "worst_score": worst_score,
        "avg_time_seconds": avg_time,
        # The bar for the trend line. A coder's papers can carry different
        # bars, so say when they do rather than drawing one line as if it
        # governed every point.
        "default_pass_threshold": DEFAULT_PASS_THRESHOLD,
        # The bar this coder's papers were actually marked against, so the PDF
        # stops carrying its own hardcoded one and disagreeing with the screen.
        "pass_threshold": (
            sorted({ch_marks.get(s_.assessment_id, DEFAULT_PASS_THRESHOLD) for s_ in sessions})[0]
            if sessions else DEFAULT_PASS_THRESHOLD),
        "pass_rate_target": PASS_RATE_TARGET,
        "pass_thresholds_vary": len({
            ch_marks.get(s_.assessment_id, DEFAULT_PASS_THRESHOLD) for s_ in sessions
        }) > 1,
        "session_history": session_history,
        "score_trend": score_trend,
        "topic_strength": topic_strength,
        "difficulty_breakdown": difficulty_breakdown,
    }


def _qkey(assessment_id, question_id) -> tuple:
    """
    What identifies a question for analytics.

    A bank id is globally unique, but a standalone question never enters the
    bank and is numbered by its position within its own paper — SA-0001,
    SA-0002 — so two standalone papers both contain an SA-0001. Keyed on the id
    alone, one paper's topic silently claimed the other's responses, and the
    two halves of this module even disagreed about which: batch-drill kept the
    first it saw, the shared meta kept the last.

    Pairing the id with its assessment removes the ambiguity, and removes it
    for papers already in the database — renumbering at generation would only
    have helped papers not yet created.
    """
    return (assessment_id, question_id)


def _build_response_meta(db: Session, f: Optional[AFilters] = None) -> tuple:
    """
    Metadata for the submitted sessions IN THE SELECTED WINDOW.

    Returns (spec_of, topic_of, submitted_session_ids), where the first two are
    callables taking an AssessmentResponse — they need the response's assessment
    to resolve it, so they resolve it rather than making five call sites each
    remember to.
    """
    base = _session_q(db, f) if f else db.query(AssessmentSession)
    submitted_sessions = base.filter(
        AssessmentSession.status == "submitted"
    ).all()
    submitted_session_ids = [s.id for s in submitted_sessions]
    session_assessment = {s.id: s.assessment_id for s in submitted_sessions}

    # Collect unique slot ids to avoid re-parsing the same slot multiple times
    slot_ids = list(set(
        s.student_slot_id for s in submitted_sessions if s.student_slot_id
    ))
    slots = (
        db.query(GeneratedAssessmentStudent)
        .filter(GeneratedAssessmentStudent.id.in_(slot_ids))
        .all()
    ) if slot_ids else []

    qid_specialty: Dict[tuple, str] = {}
    qid_topic: Dict[tuple, str] = {}
    for slot in slots:
        qs = _parse_questions(slot.questions_json)
        for q in qs:
            qid = q.get("question_id", "")
            if qid:
                key = _qkey(slot.assessment_id, qid)
                qid_specialty[key] = q.get("specialty", "") or "Unknown"
                qid_topic[key] = q.get("topic", "") or "Unknown"

    # sessions without a direct slot FK — fall back to assessment_id lookup
    sessions_without_slot = [s for s in submitted_sessions if not s.student_slot_id]
    fallback_assessment_ids = list(set(s.assessment_id for s in sessions_without_slot))
    if fallback_assessment_ids:
        fallback_slots = (
            db.query(GeneratedAssessmentStudent)
            .filter(GeneratedAssessmentStudent.assessment_id.in_(fallback_assessment_ids))
            .all()
        )
        for slot in fallback_slots:
            qs = _parse_questions(slot.questions_json)
            for q in qs:
                qid = q.get("question_id", "")
                key = _qkey(slot.assessment_id, qid)
                if qid and key not in qid_specialty:
                    qid_specialty[key] = q.get("specialty", "") or "Unknown"
                    qid_topic[key] = q.get("topic", "") or "Unknown"

    # Topics are free text: "Sepsis" and "sepsis " are one topic, not two.
    canon = canonical_topics(qid_topic.values())
    qid_topic = {k: canon.get(v, v) for k, v in qid_topic.items()}

    def _lookup(table):
        def resolve(resp) -> str:
            aid = session_assessment.get(resp.session_id)
            return table.get(_qkey(aid, resp.question_id), "Unknown")
        return resolve

    return _lookup(qid_specialty), _lookup(qid_topic), submitted_session_ids


@router.get("/analytics/by-specialty")
def analytics_by_specialty(db: Session = Depends(get_db), f: AFilters = Depends(filters)):
    """Aggregate accuracy and volume metrics grouped by specialty across all assessments.

    The specialty filter does not narrow this tab: it IS the per-specialty
    view, so every specialty stays listed and the screen marks the selected
    one. It also feeds the filter's own list of specialties."""
    spec_of, _topic_of, submitted_session_ids = _build_response_meta(db, f.without_specialty())

    if not submitted_session_ids:
        return {"specialties": []}

    responses = (
        db.query(AssessmentResponse)
        .filter(AssessmentResponse.session_id.in_(submitted_session_ids))
        .all()
    )
    sessions = (
        db.query(AssessmentSession)
        .filter(AssessmentSession.id.in_(submitted_session_ids))
        .all()
    )
    session_map = {s.id: s for s in sessions}

    # Per-specialty accumulators
    spec_map: Dict[str, Dict] = {}
    for resp in responses:
        if not answered(resp):
            continue
        sp = spec_of(resp)
        if sp not in spec_map:
            spec_map[sp] = {"correct": 0, "total": 0, "coders": set()}
        spec_map[sp]["total"] += 1
        if effective_correct(resp):
            spec_map[sp]["correct"] += 1
        sess = session_map.get(resp.session_id)
        if sess:
            spec_map[sp]["coders"].add(coder_key(sess))

    specialties = []
    total_correct = 0
    total_responses = 0
    for sp, d in spec_map.items():
        acc = round(d["correct"] / d["total"] * 100, 1) if d["total"] else None
        total_correct += d["correct"]
        total_responses += d["total"]
        specialties.append({
            "specialty": sp,
            "accuracy_pct": acc,
            "correct": d["correct"],
            "total_responses": d["total"],
            "coder_count": len(d["coders"]),
        })

    specialties.sort(key=lambda x: -(x["accuracy_pct"] or 0))
    return {
        "specialties": specialties,
        "total_correct": total_correct,
        "total_responses": total_responses,
        "overall_accuracy": round(total_correct / total_responses * 100, 1) if total_responses else None,
    }


@router.get("/analytics/by-topic")
def analytics_by_topic(db: Session = Depends(get_db), f: AFilters = Depends(filters)):
    """Aggregate accuracy and volume metrics grouped by topic across all assessments."""
    spec_of, topic_of, submitted_session_ids = _build_response_meta(db, f)

    if not submitted_session_ids:
        return {"topics": []}

    responses = (
        db.query(AssessmentResponse)
        .filter(AssessmentResponse.session_id.in_(submitted_session_ids))
        .all()
    )
    sessions = (
        db.query(AssessmentSession)
        .filter(AssessmentSession.id.in_(submitted_session_ids))
        .all()
    )
    session_map = {s.id: s for s in sessions}

    # Per-topic accumulators (also track specialty for context)
    topic_map: Dict[str, Dict] = {}
    for resp in responses:
        if not answered(resp):
            continue
        sp = spec_of(resp)
        if not f.keeps(sp):
            continue
        tp = topic_of(resp)
        if tp not in topic_map:
            topic_map[tp] = {"correct": 0, "total": 0, "coders": set(), "specialties": set()}
        topic_map[tp]["total"] += 1
        if effective_correct(resp):
            topic_map[tp]["correct"] += 1
        sess = session_map.get(resp.session_id)
        if sess:
            topic_map[tp]["coders"].add(coder_key(sess))
        topic_map[tp]["specialties"].add(sp)

    topics = []
    total_correct = 0
    total_responses = 0
    for tp, d in topic_map.items():
        acc = round(d["correct"] / d["total"] * 100, 1) if d["total"] else None
        total_correct += d["correct"]
        total_responses += d["total"]
        topics.append({
            "topic": tp,
            "accuracy_pct": acc,
            "correct": d["correct"],
            "total_responses": d["total"],
            "coder_count": len(d["coders"]),
            "specialties": sorted(d["specialties"]),
        })

    topics.sort(key=lambda x: -(x["accuracy_pct"] or 0))
    return {
        "topics": topics,
        "total_correct": total_correct,
        "total_responses": total_responses,
        "overall_accuracy": round(total_correct / total_responses * 100, 1) if total_responses else None,
    }


@router.get("/analytics/by-batch")
def analytics_by_batch(db: Session = Depends(get_db), specialty: Optional[str] = None):
    """
    Every batch, with its assessments and their scores.

    Loaded by join rather than by three unbounded table reads. This used to
    pull every assessment, every result and every session into Python and group
    them with a nested scan — the exact shape the overview was rewritten away
    from, and the comment there still explains why: fine on a few hundred rows
    and fatal on a year of them. Only SUBMITTED sessions with a result can
    contribute a score, so only those are fetched.

    With `specialty`, only batches and assessments whose papers carried it are
    listed, and score and pass rate are withheld — they belong to the whole
    mixed paper. Its accuracy is in the batch's own drill-down.
    """
    specialty = (specialty or "").strip() or None
    assessments = db.query(GeneratedAssessment).order_by(GeneratedAssessment.generated_at.desc()).all()
    if specialty:
        carrying = assessments_carrying(db, specialty)
        assessments = [a for a in assessments if a.id in carrying]

    # One pass over the rows that can actually contribute, keyed by assessment.
    rows = (db.query(AssessmentSession, AssessmentResult)
            .join(AssessmentResult, AssessmentResult.session_id == AssessmentSession.id)
            .filter(AssessmentSession.status == "submitted")
            .all())
    by_assessment: Dict[int, List] = {}
    for sess, res in rows:
        by_assessment.setdefault(sess.assessment_id, []).append((sess, res))

    # Counted separately: a coder who was issued a session is in the batch even
    # if they never submitted, and the old nested scan quietly agreed by only
    # counting submitters. Kept to submitters so the number does not change
    # meaning here — pending and lapsed are reported beside it instead.
    pending_rows = (db.query(AssessmentSession.assessment_id, AssessmentSession.status,
                             func.count(AssessmentSession.id))
                    .group_by(AssessmentSession.assessment_id, AssessmentSession.status)
                    .all())
    status_by_assessment: Dict[int, Dict[str, int]] = {}
    for aid, status, n in pending_rows:
        status_by_assessment.setdefault(aid, {})[status] = n

    issued_rows = db.query(
        AssessmentSession.assessment_id,
        AssessmentSession.employee_id,
        AssessmentSession.coder_name,
    ).all()
    issued_by_assessment: Dict[int, set] = {}
    for sess in issued_rows:
        issued_by_assessment.setdefault(sess.assessment_id, set()).add(coder_key(sess))

    marks = _thresholds(db)
    batch_map: Dict[str, Dict] = {}
    for a in assessments:
        bkey = batch_key_value(a.batch_name)
        if bkey not in batch_map:
            batch_map[bkey] = {
                "batch_name": batch_label(a.batch_name),
                "batch_key": bkey,
                "assessments": [], "all_scores": [], "all_passes": [],
                "submitted_coders": set(), "issued_coders": set(),
                "issued_count": 0, "pending": 0, "in_progress": 0, "expired": 0,
            }

        a_mark = marks.get(a.id, DEFAULT_PASS_THRESHOLD)
        a_scores, a_passes = [], []
        for s, r in by_assessment.get(a.id, []):
            a_scores.append(r.score_pct)
            # A batch can span assessments with different bars, so the pass
            # flag has to travel with the score — a bare list of numbers
            # cannot be re-judged later against one mark without lying.
            a_passes.append(r.score_pct >= a_mark)
            batch_map[bkey]["submitted_coders"].add(coder_key(s))

        batch_map[bkey]["issued_coders"].update(issued_by_assessment.get(a.id, set()))

        counts = status_by_assessment.get(a.id, {})
        batch_map[bkey]["issued_count"] += sum(counts.values())
        for st in ("pending", "in_progress", "expired"):
            batch_map[bkey][st] += counts.get(st, 0)

        a_pass_rate = round(sum(a_passes) / len(a_passes) * 100, 1) if a_passes else None
        a_avg = round(sum(a_scores) / len(a_scores), 1) if a_scores else None
        if specialty:
            a_pass_rate = a_avg = None
        batch_map[bkey]["all_scores"].extend(a_scores)
        batch_map[bkey].setdefault("all_passes", []).extend(a_passes)
        batch_map[bkey]["assessments"].append({
            "assessment_id": a.id,
            "assessment_name": a.assessment_name,
            "generated_at": a.generated_at.isoformat() if a.generated_at else None,
            "submitted_count": len(a_scores),
            "pass_rate": a_pass_rate,
            "avg_score": a_avg,
        })

    batches = []
    for batch_name, d in batch_map.items():
        scores = d["all_scores"]
        issued = len(d["issued_coders"])
        issued_count = d["issued_count"]
        submitted = len(scores)
        batches.append({
            "batch_name": d["batch_name"],
            "batch_key": d["batch_key"],
            "assessment_count": len(d["assessments"]),
            "total_coders": issued,
            "submitted_coders": len(d["submitted_coders"]),
            "issued_count": issued_count,
            "submitted_count": submitted,
            # 5 of 50 must not read like 5 of 5. The counts sit beside the
            # submitted figure rather than being inferred from it.
            "pending_count": d["pending"],
            "in_progress_count": d["in_progress"],
            "expired_count": d["expired"],
            "completion_rate": round(submitted / issued_count * 100, 1)
            if issued_count else None,
            "avg_score": (round(sum(scores) / len(scores), 1) if scores else None) if not specialty else None,
            "pass_rate": (round(sum(d.get("all_passes", [])) / len(d["all_passes"]) * 100, 1)
                          if d.get("all_passes") and not specialty else None),
            "assessments": d["assessments"],
        })

    batches.sort(key=lambda b: b["batch_key"] == "__ungrouped__")  # null batch last
    return {"batches": batches, "specialty": specialty}


@router.get("/analytics/batch-drill")
def analytics_batch_drill(
    batch_name: Optional[str] = Query(default=None),
    batch_key: Optional[str] = Query(default=None),
    specialty: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    """
    One batch: TNI, coder x topic matrix, scores.

    With `specialty`, only the papers carrying it and only its answers count;
    a paper's score and pass belong to the whole mixed paper, so pass rate and
    average score are withheld and each coder's figures become their accuracy
    on that specialty's answers, first paper to latest (`score_basis`).
    """
    specialty = (specialty or "").strip() or None
    if batch_key == "__ungrouped__" or (batch_key is None and batch_name == "Ungrouped"):
        assessments = db.query(GeneratedAssessment).filter(
            GeneratedAssessment.batch_name.is_(None)).all()
        out_name = "Ungrouped"
    else:
        actual_batch = batch_name
        if batch_key and batch_key.startswith("name:"):
            actual_batch = batch_key[5:]
        if actual_batch is None:
            raise HTTPException(status_code=400, detail="batch_name or batch_key is required")
        assessments = db.query(GeneratedAssessment).filter(
            GeneratedAssessment.batch_name == actual_batch).all()
        out_name = actual_batch

    if not assessments:
        raise HTTPException(status_code=404, detail="Batch not found")

    assessment_ids = [a.id for a in assessments]
    sessions = db.query(AssessmentSession).filter(
        AssessmentSession.assessment_id.in_(assessment_ids),
        AssessmentSession.status == "submitted"
    ).order_by(AssessmentSession.submitted_at.asc()).all()
    if specialty:
        keep = set(sessions_carrying(
            db, [(s.id, s.student_slot_id, s.assessment_id) for s in sessions], specialty))
        sessions = [s for s in sessions if s.id in keep]

    session_ids = [s.id for s in sessions]
    responses = db.query(AssessmentResponse).filter(AssessmentResponse.session_id.in_(session_ids)).all()
    results = db.query(AssessmentResult).filter(AssessmentResult.session_id.in_(session_ids)).all()
    result_map = {r.session_id: r for r in results}

    # Build qid→topic/specialty map
    slot_ids = list(set(s.student_slot_id for s in sessions if s.student_slot_id))
    slots = db.query(GeneratedAssessmentStudent).filter(GeneratedAssessmentStudent.id.in_(slot_ids)).all() if slot_ids else []
    fallback_slots = db.query(GeneratedAssessmentStudent).filter(GeneratedAssessmentStudent.assessment_id.in_(assessment_ids)).all()

    # Keyed by (assessment_id, question_id), the same as the shared meta. Keyed
    # on the id alone these two halves of the module disagreed: this one kept
    # the first standalone SA-0001 it saw and the other kept the last, so the
    # drill and the topic tab reported different topics for identical data.
    qid_topic: Dict[tuple, str] = {}
    qid_specialty: Dict[tuple, str] = {}
    for slot in list(slots) + list(fallback_slots):
        for q in _parse_questions(slot.questions_json):
            qid = q.get("question_id", "")
            key = _qkey(slot.assessment_id, qid)
            if qid and key not in qid_topic:
                qid_topic[key] = q.get("topic", "") or "Unknown"
                qid_specialty[key] = q.get("specialty", "") or "Unknown"
    if specialty:
        # Only this specialty's questions: its topics, its answers.
        qid_topic = {k: v for k, v in qid_topic.items() if qid_specialty.get(k) == specialty}

    canon = canonical_topics(qid_topic.values())
    qid_topic = {k: canon.get(v, v) for k, v in qid_topic.items()}

    # coder → topic accuracy
    coder_topic: Dict[str, Dict[str, Dict]] = {}
    coder_label: Dict[str, Dict[str, Any]] = {}
    coder_sessions: Dict[str, List] = {}

    session_map = {s.id: s for s in sessions}
    # Per session, correct/total on the answers counted — under a specialty,
    # that specialty's accuracy is what stands in for the paper's score.
    spec_by_session: Dict[int, List[int]] = {}
    for resp in responses:
        if not answered(resp):
            continue
        s = session_map.get(resp.session_id)
        if not s:
            continue
        coder = coder_key(s)
        # coder_key is the employee id where there is one, so it identifies but
        # does not NAME. Carry the readable label alongside, or the matrix shows
        # a column of bare ids nobody can match to a person.
        qk = _qkey(s.assessment_id, resp.question_id)
        if specialty and qk not in qid_topic:
            continue
        coder_label.setdefault(coder, {"coder_name": s.coder_name, "employee_id": s.employee_id})
        topic = qid_topic.get(qk, "Unknown")
        coder_topic.setdefault(coder, {}).setdefault(topic, {"correct": 0, "total": 0})
        coder_topic[coder][topic]["total"] += 1
        ok = bool(effective_correct(resp))
        if ok:
            coder_topic[coder][topic]["correct"] += 1
        sa = spec_by_session.setdefault(s.id, [0, 0])
        sa[0] += int(ok)
        sa[1] += 1

    for s in sessions:
        r = result_map.get(s.id)
        if specialty:
            c, t = spec_by_session.get(s.id, [0, 0])
            if not (r and t):
                continue
            pct = c / t * 100
        else:
            pct = r.score_pct if r else None
        if r:
            coder_label.setdefault(coder_key(s),
                                   {"coder_name": s.coder_name, "employee_id": s.employee_id})
            coder_sessions.setdefault(coder_key(s), []).append({
                "score_pct": pct,
                "submitted_at": r.submitted_at,
                "assessment_name": next((a.assessment_name for a in assessments if a.id == s.assessment_id), ""),
            })

    # All topics in this batch
    all_topics = sorted(set(qid_topic.values()))

    # Coder matrix rows
    coder_rows = []
    for coder, topic_data in coder_topic.items():
        label = coder_label.get(coder, {"coder_name": coder, "employee_id": None})
        row: Dict[str, Any] = {
            "coder_name": label["coder_name"],
            "employee_id": label["employee_id"],
            "topics": {},
        }
        for topic in all_topics:
            d = topic_data.get(topic)
            row["topics"][topic] = round(d["correct"] / d["total"] * 100, 1) if d and d["total"] else None
            # 100% off one question and 100% off twenty are not the same
            # evidence, and the cell showed them identically. The counts travel
            # with the percentage so the screen can say which it is looking at.
            row.setdefault("topic_counts", {})[topic] = (
                {"correct": d["correct"], "total": d["total"]} if d and d["total"] else None)

        sess_list = coder_sessions.get(coder, [])
        if sess_list:
            sess_list_sorted = sorted(sess_list, key=lambda x: x["submitted_at"] or "")
            row["latest_score"] = round(sess_list_sorted[-1]["score_pct"], 1)
            row["first_score"] = round(sess_list_sorted[0]["score_pct"], 1)
            row["delta"] = round(row["latest_score"] - row["first_score"], 1) if len(sess_list_sorted) > 1 else None
            row["assessment_count"] = len(sess_list_sorted)
        else:
            row["latest_score"] = None
            row["first_score"] = None
            row["delta"] = None
            row["assessment_count"] = 0
        coder_rows.append(row)

    coder_rows.sort(key=lambda x: -(x["latest_score"] or 0))

    # Topic summary
    topic_summary = []
    for topic in all_topics:
        corrects, totals = 0, 0
        for coder, td in coder_topic.items():
            d = td.get(topic)
            if d:
                corrects += d["correct"]
                totals += d["total"]
        acc = round(corrects / totals * 100, 1) if totals else None
        topic_summary.append({
            "topic": topic,
            "accuracy_pct": acc,
            "correct": corrects,
            "total": totals,
        })

    # The TNI bands topics on the RAG bands (85 / 75) and tags those resting on
    # too few answers as limited. weak/strong come from it so the boxes, the
    # PDF and the TNI agree; limited topics sort after the ones to act on.
    tni = build_tni(db, assessments, specialty=specialty)
    tni_by_key = {t["topic_key"]: t for t in tni["topics"]}
    for t in topic_summary:
        bt = tni_by_key.get(topic_key(t["topic"])) or {}
        t["band"] = bt.get("band")
        t["limited"] = bool(bt.get("limited"))
    weak_topics = sorted([t for t in topic_summary if t["band"] in ("red", "amber")],
                         key=lambda x: (x["limited"], x["accuracy_pct"]))
    strong_topics = sorted([t for t in topic_summary if t["band"] == "green"],
                           key=lambda x: -(x["accuracy_pct"] or 0))

    all_scores = [result_map[s.id].score_pct for s in sessions if s.id in result_map]
    # This view spans assessments, so each score keeps the bar it was judged on.
    topic_marks = _thresholds(db)
    all_passes = [result_map[s.id].score_pct >= topic_marks.get(s.assessment_id, DEFAULT_PASS_THRESHOLD)
                  for s in sessions if s.id in result_map]
    spec_acc = None
    if specialty:
        # Whole-paper figures say nothing about one specialty: withheld.
        all_scores, all_passes = [], []
        c = sum(v[0] for v in spec_by_session.values())
        t = sum(v[1] for v in spec_by_session.values())
        spec_acc = {"correct": c, "total": t, "accuracy_pct": round(c / t * 100, 1) if t else None}

    return {
        "batch_name": out_name,
        "assessment_count": len(assessments),
        "total_coders": len(coder_topic),
        "submitted_count": len(session_ids),
        "avg_score": round(sum(all_scores) / len(all_scores), 1) if all_scores else None,
        "pass_rate": (round(sum(all_passes) / len(all_passes) * 100, 1)
                      if all_passes else None),
        # Both bars, so the PDF judges each figure against its own kind.
        "pass_rate_target": PASS_RATE_TARGET,
        "default_pass_threshold": DEFAULT_PASS_THRESHOLD,
        "all_topics": all_topics,
        "coder_rows": coder_rows,
        "topic_summary": topic_summary,
        "weak_topics": weak_topics,
        "strong_topics": strong_topics,
        "weak_below": GREEN_AT,
        "strong_at": GREEN_AT,
        "amber_at": AMBER_AT,
        "tni": tni,
        "assessments": [{"id": a.id, "name": a.assessment_name, "generated_at": a.generated_at.isoformat() if a.generated_at else None} for a in assessments],
        "specialty": specialty,
        "specialty_accuracy": spec_acc,
        # What a coder row's latest/first/delta are measured in.
        "score_basis": "specialty_accuracy" if specialty else "paper_score",
    }


@router.get("/analytics/batch-drill/{batch_name}")
def analytics_batch_drill_legacy(batch_name: str, db: Session = Depends(get_db)):
    return analytics_batch_drill(batch_name=batch_name, batch_key=None, specialty=None, db=db)


@router.get("/analytics/coder-matrix.xlsx")
def coder_matrix_export(db: Session = Depends(get_db), f: AFilters = Depends(filters)):
    """
    The whole grid, not the page.

    The screen pages the rows because that is what stays readable; this answers
    the other question — every coder against every specialty in one sheet. It
    takes the same window as the screen, and deliberately ignores the paging.
    """
    import io
    from fastapi.responses import StreamingResponse
    from services.excel_service import export_grid

    data = analytics_coder_matrix(db=db, f=f)
    specialties = data["specialties"]

    rows = [{
        "label": c["coder_name"],
        "sub": c.get("employee_id"),
        "values": {sp: c["specialties"].get(sp) for sp in specialties},
        "overall": c["avg_score"],
    } for c in data["coders"]]

    payload = export_grid(
        "Coder Matrix", "Coder",
        [{"key": sp, "label": sp, "sub": None} for sp in specialties],
        rows,
        overall=not f.specialty,
    )
    return StreamingResponse(
        io.BytesIO(payload),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=content_disposition("Assessment_Coder_Matrix.xlsx", "Coder_Matrix.xlsx"),
    )


@router.get("/analytics/coder-report.pdf")
def assessment_coder_report_pdf(
    coder_name: Optional[str] = None,
    employee_id: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    exclude_session_ids: Optional[str] = None,
    batch_name: Optional[str] = None,
    db: Session = Depends(get_db),
):
    from fastapi.responses import StreamingResponse
    import io
    data = analytics_coder(
        coder_name=coder_name,
        employee_id=employee_id,
        date_from=date_from,
        date_to=date_to,
        exclude_session_ids=exclude_session_ids,
        batch_name=batch_name,
        db=db,
    )
    if not data:
        raise HTTPException(status_code=404, detail="No assessment history found for this coder.")
    from services.pdf_report_service import generate_assessment_coder_report_pdf
    display_name = data.get("coder_name") or coder_name or employee_id or "Coder"
    pdf_bytes = generate_assessment_coder_report_pdf(display_name, data)
    safe_name = display_name.replace(" ", "_")
    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers=content_disposition(f"{safe_name}_Assessment_Report.pdf", "Assessment_Report.pdf"),
    )


@router.get("/analytics/batch-report.pdf")
def assessment_batch_report_pdf(
    batch_name: str,
    batch_key: Optional[str] = None,
    specialty: Optional[str] = None,
    db: Session = Depends(get_db),
):
    from fastapi.responses import StreamingResponse
    import io
    data = analytics_batch_drill(batch_name=batch_name, batch_key=batch_key, specialty=specialty, db=db)
    from services.pdf_report_service import generate_assessment_batch_report_pdf
    pdf_bytes = generate_assessment_batch_report_pdf(data)
    safe_name = batch_name.replace(" ", "_")
    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers=content_disposition(f"{safe_name}_Batch_Report.pdf", "Assessment_Batch_Report.pdf"),
    )


@router.get("/analytics/batch-tni.xlsx")
def assessment_batch_tni_xlsx(
    batch_name: str,
    batch_key: Optional[str] = None,
    specialty: Optional[str] = None,
    db: Session = Depends(get_db),
):
    """The batch TNI as a workbook: topics, questions, per-coder actions and progress."""
    from fastapi.responses import StreamingResponse
    import io
    from services.assessment_tni_export import tni_workbook
    data = analytics_batch_drill(batch_name=batch_name, batch_key=batch_key, specialty=specialty, db=db)
    payload = tni_workbook(data)
    safe_name = batch_name.replace(" ", "_")
    return StreamingResponse(
        io.BytesIO(payload),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=content_disposition(f"{safe_name}_TNI.xlsx", "Assessment_Batch_TNI.xlsx"),
    )


@router.get("/analytics/batch-coder-reports.zip")
def assessment_batch_coder_reports_zip(
    batch_name: str,
    batch_key: Optional[str] = None,
    db: Session = Depends(get_db),
):
    """Download a ZIP of individual coder PDF reports for every coder in a batch."""
    import io
    import zipfile
    from fastapi.responses import StreamingResponse
    from services.pdf_report_service import generate_assessment_coder_report_pdf

    # Resolve batch to assessment IDs (mirrors analytics_batch_drill logic)
    actual_batch = None
    if batch_key and batch_key.startswith("name:"):
        actual_batch = batch_key[5:]
    elif batch_key == "__ungrouped__" or (batch_key is None and batch_name == "Ungrouped"):
        actual_batch = None
    else:
        actual_batch = batch_name

    if actual_batch is not None:
        assessments = db.query(GeneratedAssessment).filter(
            GeneratedAssessment.batch_name == actual_batch
        ).all()
    else:
        assessments = db.query(GeneratedAssessment).filter(
            GeneratedAssessment.batch_name.is_(None)
        ).all()

    if not assessments:
        raise HTTPException(status_code=404, detail="Batch not found")

    assessment_ids = [a.id for a in assessments]
    sessions = db.query(AssessmentSession).filter(
        AssessmentSession.assessment_id.in_(assessment_ids),
        AssessmentSession.status == "submitted",
    ).all()

    # Identify by (name, employee_id): two coders sharing a name are two people,
    # and merging them into one PDF misattributes both.
    coders = sorted(
        {(s.coder_name, s.employee_id) for s in sessions},
        key=lambda c: (c[0], c[1] or ""),   # employee_id is nullable; None won't sort against str
    )
    if not coders:
        raise HTTPException(status_code=404, detail="No submitted sessions found in this batch.")

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for coder_name, employee_id in coders:
            data = analytics_coder(
                coder_name=coder_name,
                employee_id=employee_id,
                batch_name="Ungrouped" if actual_batch is None else actual_batch,
                db=db,
            )
            if not data:
                continue
            pdf_bytes = generate_assessment_coder_report_pdf(coder_name, data)
            safe_name = coder_name.replace(" ", "_")
            suffix = f"_{employee_id}" if employee_id else ""
            zf.writestr(f"{safe_name}{suffix}_Assessment_Report.pdf", pdf_bytes)

    zip_buf.seek(0)
    safe_batch = batch_name.replace(" ", "_").replace("/", "-")
    return StreamingResponse(
        zip_buf,
        media_type="application/zip",
        headers=content_disposition(f"{safe_batch}_Coder_Reports.zip", "Coder_Reports.zip"),
    )


# Shared with the batch TNI, so a question flagged on the Question Signals tab is
# the same question the TNI says to check before teaching.
_question_signal = question_signal
_question_signal_key = signal_key


@router.get("/analytics/question-signals")
def analytics_question_signals(
    db: Session = Depends(get_db),
    f: AFilters = Depends(filters),
    min_attempts: int = 5,
):
    """
    What the questions themselves are telling us.

    Every other tab measures coders. This one measures the paper: which
    questions are teaching, which are merely hard, and which are broken. A
    question everyone gets wrong is not automatically a training gap — it can
    equally be a bad key or a misleading stem, and the difference matters
    because one costs a lesson and the other costs the question.

    Distractor spread is the part that tells them apart, and it has to be
    computed on the option TEXT rather than the letter: options are shuffled
    per coder, so one coder's "B" is not another's. Counting letters would
    have produced an even 25% spread on every question — noise wearing the
    costume of a finding.
    """
    sessions = _session_q(db, f).filter(AssessmentSession.status == "submitted").all()
    session_ids = [s.id for s in sessions]
    if not session_ids:
        return {"questions": [], "summary": {}, "min_attempts": min_attempts}

    responses = db.query(AssessmentResponse).filter(
        AssessmentResponse.session_id.in_(session_ids)
    ).all()

    # Each coder saw their own arrangement, so the mapping from letter to text
    # is per slot, not global.
    slot_ids = list({s.student_slot_id for s in sessions if s.student_slot_id})
    slots = (db.query(GeneratedAssessmentStudent)
             .filter(GeneratedAssessmentStudent.id.in_(slot_ids)).all()
             if slot_ids else [])
    slot_questions: Dict[int, Dict[str, Dict]] = {}
    meta: Dict[tuple, Dict] = {}
    for slot in slots:
        by_qid = {}
        for q in _parse_questions(slot.questions_json):
            qid = q.get("question_id")
            if not qid:
                continue
            by_qid[qid] = q
            meta.setdefault(_question_signal_key(slot.assessment_id, qid), {
                "question_text": q.get("question_text", ""),
                "topic": q.get("topic") or "Unknown",
                "specialty": q.get("specialty") or "Unknown",
                "difficulty": q.get("difficulty") or "Unknown",
            })
        slot_questions[slot.id] = by_qid

    session_slot = {s.id: s.student_slot_id for s in sessions}
    session_assessment = {s.id: s.assessment_id for s in sessions}

    stats: Dict[tuple, Dict] = {}
    for r in responses:
        if r.voided:
            continue
        qid = r.question_id
        key = _question_signal_key(session_assessment.get(r.session_id), qid)
        if f.specialty and not f.keeps(meta.get(key, {}).get("specialty")):
            continue
        d = stats.setdefault(key, {"question_id": qid, "attempts": 0, "correct": 0, "blank": 0,
                                   "options": {}, "coders": set()})
        d["attempts"] += 1
        if effective_correct(r):
            d["correct"] += 1
        if not r.selected_answer:
            d["blank"] += 1
            continue

        q = slot_questions.get(session_slot.get(r.session_id) or -1, {}).get(qid)
        if not q:
            continue
        text = q.get(f"option_{r.selected_answer.lower()}")
        if text is None:
            continue
        opt = d["options"].setdefault(text, {"text": text, "count": 0, "correct": False})
        opt["count"] += 1
        if r.selected_answer == q.get("correct_answer"):
            opt["correct"] = True

    questions = []
    for key, d in stats.items():
        if d["attempts"] < min_attempts:
            continue
        qid = d["question_id"]
        m = meta.get(key, {})
        acc = round(d["correct"] / d["attempts"] * 100, 1) if d["attempts"] else None
        opts = sorted(d["options"].values(), key=lambda o: -o["count"])
        for o in opts:
            o["pct"] = round(o["count"] / d["attempts"] * 100, 1)

        # The distractor that beat the answer. When one wrong option outdraws
        # the right one, the question is not just hard — something in it is
        # actively pointing the wrong way.
        top_wrong = next((o for o in opts if not o["correct"]), None)
        chosen_answer = next((o for o in opts if o["correct"]), None)
        misleading = bool(
            top_wrong and chosen_answer and top_wrong["count"] > chosen_answer["count"]
        ) or bool(top_wrong and not chosen_answer)

        questions.append({
            "question_key": "|".join(str(part) for part in key),
            "question_id": qid,
            "question_text": m.get("question_text", ""),
            "topic": m.get("topic", "Unknown"),
            "specialty": m.get("specialty", "Unknown"),
            "difficulty": m.get("difficulty", "Unknown"),
            "attempts": d["attempts"],
            "accuracy_pct": acc,
            "blank_pct": round(d["blank"] / d["attempts"] * 100, 1) if d["attempts"] else 0.0,
            "options": opts,
            "top_distractor": top_wrong,
            "misleading": misleading,
            "signal": _question_signal(acc, misleading, d["blank"], d["attempts"]),
        })

    canon = canonical_topics(q["topic"] for q in questions)
    for q in questions:
        q["topic"] = canon.get(q["topic"], q["topic"])
    questions.sort(key=lambda q: (q["accuracy_pct"] if q["accuracy_pct"] is not None else 999))

    thin = sum(1 for d in stats.values() if d["attempts"] < min_attempts)
    counts: Dict[str, int] = {}
    for q in questions:
        counts[q["signal"]] = counts.get(q["signal"], 0) + 1

    return {
        "questions": questions,
        "min_attempts": min_attempts,
        "summary": {
            "scored": len(questions),
            "too_few_attempts": thin,
            "by_signal": counts,
        },
    }


@router.get("/analytics/coder-matrix")
def analytics_coder_matrix(db: Session = Depends(get_db), f: AFilters = Depends(filters)):
    spec_of, _topic_of, submitted_session_ids = _build_response_meta(db, f)
    if not submitted_session_ids:
        return {"coders": [], "specialties": []}

    sessions = db.query(AssessmentSession).filter(
        AssessmentSession.id.in_(submitted_session_ids)
    ).all()
    responses = db.query(AssessmentResponse).filter(
        AssessmentResponse.session_id.in_(submitted_session_ids)
    ).all()
    results = db.query(AssessmentResult).filter(
        AssessmentResult.session_id.in_(submitted_session_ids)
    ).all()

    session_map = {s.id: s for s in sessions}
    result_map = {r.session_id: r for r in results}

    # coder → specialty → {correct, total}. Keyed by coder_key, not by name:
    # grouping on the typed name alone merged two people who share one into a
    # single row, which is the identity rule the rest of this module follows.
    coder_spec: Dict[str, Dict[str, Dict]] = {}
    coder_overall: Dict[str, List[float]] = {}
    coder_label: Dict[str, Dict[str, Any]] = {}

    for resp in responses:
        if not answered(resp):
            continue
        s = session_map.get(resp.session_id)
        if not s:
            continue
        sp = spec_of(resp)
        if not f.keeps(sp):
            continue
        key = coder_key(s)
        coder_label.setdefault(key, {"coder_name": s.coder_name, "employee_id": s.employee_id})
        coder_spec.setdefault(key, {}).setdefault(sp, {"correct": 0, "total": 0})
        coder_spec[key][sp]["total"] += 1
        if effective_correct(resp):
            coder_spec[key][sp]["correct"] += 1

    for s in sessions:
        r = result_map.get(s.id)
        if r:
            coder_overall.setdefault(coder_key(s), []).append(r.score_pct)

    all_specialties = sorted(set(sp for c in coder_spec.values() for sp in c.keys()))

    coders = []
    for coder, spec_data in coder_spec.items():
        label = coder_label.get(coder, {"coder_name": coder, "employee_id": None})
        row: Dict[str, Any] = {
            "coder_name": label["coder_name"],
            "employee_id": label["employee_id"],
            "specialties": {},
            "specialty_counts": {},
        }
        for sp in all_specialties:
            d = spec_data.get(sp)
            row["specialties"][sp] = round(d["correct"] / d["total"] * 100, 1) if d and d["total"] else None
            row["specialty_counts"][sp] = (
                {"correct": d["correct"], "total": d["total"]} if d and d["total"] else None
            )
        scores = coder_overall.get(coder, [])
        # A paper's score is about the whole mixed paper — withheld under a
        # specialty, where the one column is the figure that applies.
        row["avg_score"] = (round(sum(scores) / len(scores), 1) if scores else None) if not f.specialty else None
        row["assessments_taken"] = len(scores)
        gaps = [
            {"specialty": sp, "accuracy_pct": acc, "correct": row["specialty_counts"][sp]["correct"],
             "total": row["specialty_counts"][sp]["total"]}
            for sp, acc in row["specialties"].items()
            if acc is not None and acc < DEFAULT_PASS_THRESHOLD and row["specialty_counts"].get(sp)
        ]
        gaps.sort(key=lambda x: (x["accuracy_pct"], -x["total"], x["specialty"]))
        row["gap_count"] = len(gaps)
        row["weakest_specialty"] = gaps[0] if gaps else None
        coders.append(row)

    if f.specialty:
        coders.sort(key=lambda x: (x["specialties"].get(f.specialty) if x["specialties"].get(f.specialty)
                                   is not None else 999, (x["coder_name"] or "").casefold()))
    else:
        coders.sort(key=lambda x: (-(x["gap_count"] or 0), x["avg_score"] if x["avg_score"] is not None else 999))
    return {
        "coders": coders,
        "specialties": all_specialties,
        "specialty": f.specialty,
        # The bar the UI should mark "below threshold" against.
        "default_pass_threshold": DEFAULT_PASS_THRESHOLD,
    }
