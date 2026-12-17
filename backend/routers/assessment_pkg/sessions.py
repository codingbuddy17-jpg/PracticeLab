"""
Assessment Sessions router — trainer-side session management.
Handles creating sessions per coder, listing status, coder list upload.
"""
import io
import random
import string
from datetime import datetime, timezone, timedelta
from services.timeutil import as_utc
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import and_, or_, func
from sqlalchemy.orm import Session

import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment
from services.excel_style import NAVY

from database import get_db
from models import (
    GeneratedAssessment, GeneratedAssessmentStudent, AssessmentSession,
    AssessmentResult, AssessmentResponse,
)
from services import session_claim, session_events, assessment_release
from routers.assessment_pkg.security import require_passphrase

router = APIRouter()

SESSION_EXPIRY_HOURS = 8


def _make_token() -> str:
    """Generate a readable unique session token like ASM-X7K2M9QP."""
    chars = string.ascii_uppercase + string.digits
    suffix = "".join(random.choices(chars, k=8))
    return f"ASM-{suffix}"


class CoderItem(BaseModel):
    coder_name: str
    employee_id: Optional[str] = None


class CreateSessionsRequest(BaseModel):
    assessment_id: int
    duration_minutes: int
    coders: List[CoderItem]


@router.post("/sessions/create")
def create_sessions(req: CreateSessionsRequest, db: Session = Depends(get_db)):
    """Create one session token per coder for a generated assessment."""
    assessment = db.query(GeneratedAssessment).filter(
        GeneratedAssessment.id == req.assessment_id
    ).first()
    if not assessment:
        raise HTTPException(status_code=404, detail="Assessment not found")

    if req.duration_minutes < 5 or req.duration_minutes > 480:
        raise HTTPException(status_code=400, detail="Duration must be between 5 and 480 minutes")

    if not req.coders:
        raise HTTPException(status_code=400, detail="At least one coder required")

    # Check if sessions already exist for this assessment
    existing = db.query(AssessmentSession).filter(
        AssessmentSession.assessment_id == req.assessment_id
    ).count()
    if existing > 0:
        raise HTTPException(
            status_code=409,
            detail=f"Sessions already exist for this assessment ({existing} sessions). Delete them first to regenerate."
        )

    expires_at = datetime.now(timezone.utc) + timedelta(hours=SESSION_EXPIRY_HOURS)

    # A fixed handful of statements whatever the batch size: one uniqueness
    # check per 500 codes, one read of the paper slots, one batched INSERT.
    # Per coder it was a token query and a slot query, each of which also
    # flushed the previous coder's row on its own.
    from services.session_tokens import unique_tokens
    people = [(c.coder_name.strip(), c.employee_id) for c in req.coders if c.coder_name.strip()]
    codes = unique_tokens(db, _make_token, "assessment_sessions", "session_token", len(people))
    labels = {n for n, _ in people}
    slots = {}
    for s in db.query(GeneratedAssessmentStudent).filter(
            GeneratedAssessmentStudent.assessment_id == req.assessment_id
    ).order_by(GeneratedAssessmentStudent.id).all():
        if s.student_label in labels:
            slots.setdefault(s.student_label, s.id)   # the first match, as before

    from sqlalchemy import insert
    created, rows = [], []
    for (name, emp), token in zip(people, codes):
        rows.append({
            "session_token": token,
            "assessment_id": req.assessment_id,
            "coder_name": name,
            "employee_id": emp.strip() if emp else None,
            "duration_minutes": req.duration_minutes,
            "expires_at": expires_at,
            "status": "pending",
            "student_slot_id": slots.get(name),
        })
        created.append({
            "coder_name": name,
            "employee_id": emp,
            "session_token": token,
        })
    for i in range(0, len(rows), 200):
        db.execute(insert(AssessmentSession).values(rows[i:i + 200]))

    db.commit()
    return {
        "assessment_id": req.assessment_id,
        "duration_minutes": req.duration_minutes,
        "expires_at": expires_at.isoformat(),
        "sessions": created,
    }


@router.get("/sessions/parse-coders")
def download_coder_template():
    """Download a blank XLSX template for bulk coder upload."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Coders"
    headers = ["Coder_Name", "Employee_ID"]
    fill = PatternFill("solid", fgColor=NAVY)
    font = Font(bold=True, color="FFFFFF")
    for col, h in enumerate(headers, start=1):
        c = ws.cell(row=1, column=col, value=h)
        c.font = font
        c.fill = fill
        c.alignment = Alignment(horizontal="center")
    # Sample rows
    ws.cell(row=2, column=1, value="Jane Smith")
    ws.cell(row=2, column=2, value="EMP001")
    ws.cell(row=3, column=1, value="John Doe")
    ws.cell(row=3, column=2, value="EMP002")
    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 20
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="coder_list_template.xlsx"'},
    )


@router.post("/sessions/parse-coders")
async def parse_coder_file(file: UploadFile = File(...)):
    """Parse an uploaded XLSX coder list and return [{coder_name, employee_id}]."""
    contents = await file.read()
    try:
        wb = openpyxl.load_workbook(io.BytesIO(contents))
        ws = wb.active
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not parse file: {exc}")

    headers = [str(ws.cell(row=1, column=c).value or "").strip() for c in range(1, ws.max_column + 1)]

    def col(name: str) -> Optional[int]:
        try:
            return headers.index(name) + 1
        except ValueError:
            return None

    name_col = col("Coder_Name")
    id_col = col("Employee_ID")
    if not name_col:
        raise HTTPException(status_code=400, detail="Missing required column: Coder_Name")

    coders = []
    for row in range(2, ws.max_row + 1):
        name = str(ws.cell(row=row, column=name_col).value or "").strip()
        if not name:
            continue
        emp_id = str(ws.cell(row=row, column=id_col).value or "").strip() if id_col else ""
        coders.append({"coder_name": name, "employee_id": emp_id or None})

    return {"coders": coders, "count": len(coders)}


@router.get("/{assessment_id}/sessions")
def list_sessions(assessment_id: int,
                  search: Optional[str] = None,
                  status: Optional[str] = None,
                  page: Optional[int] = Query(default=None, ge=1),
                  page_size: int = Query(default=50, ge=1, le=200),
                  db: Session = Depends(get_db)):
    """List all sessions for an assessment with current status and scores."""
    q = db.query(AssessmentSession).filter(
        AssessmentSession.assessment_id == assessment_id
    )
    now = datetime.now(timezone.utc)
    if status:
        if status == "expired":
            q = q.filter(or_(
                AssessmentSession.status == "expired",
                and_(AssessmentSession.status == "pending",
                     AssessmentSession.expires_at.isnot(None),
                     AssessmentSession.expires_at < now),
            ))
        else:
            q = q.filter(AssessmentSession.status == status)
    if search and search.strip():
        needle = f"%{search.strip()}%"
        q = q.filter((AssessmentSession.coder_name.ilike(needle)) |
                     (AssessmentSession.employee_id.ilike(needle)))
    total = q.count()
    q = q.order_by(AssessmentSession.coder_name)
    if page is not None:
        q = q.offset((page - 1) * page_size).limit(page_size)
    sessions = q.all()

    # Which sessions carry a trainer correction, in one query rather than per
    # row — the badge is on every row, so a per-row lookup would be an N+1.
    corrected_ids = {
        r[0] for r in db.query(AssessmentResponse.session_id)
        .filter(AssessmentResponse.session_id.in_([s.id for s in sessions] or [-1]),
                AssessmentResponse.override_is_correct.isnot(None))
        .distinct().all()
    }

    paper = db.query(GeneratedAssessment).filter(
        GeneratedAssessment.id == assessment_id).first()
    rows = []
    # One query for the page rather than one per session.
    results_by_session = {r.session_id: r for r in db.query(AssessmentResult)
        .filter(AssessmentResult.session_id.in_([s.id for s in sessions])).all()} \
        if sessions else {}

    for s in sessions:
        # The sweep persists this now, so the status on the row is the status.
        # Computing it here as well was how "expired" came to exist on one
        # screen and nowhere else — analytics read the column and saw a session
        # still pending months after its window closed. Kept as a fallback for
        # the moment between a window lapsing and the next sweep landing.
        effective_status = "expired" if (
            s.status == "pending" and s.expires_at is not None
            and now > as_utc(s.expires_at)
        ) else s.status

        result = results_by_session.get(s.id)
        until = assessment_release.review_until(paper, s)
        rows.append({
            "session_id": s.id,
            "session_token": s.session_token,
            "coder_name": s.coder_name,
            "employee_id": s.employee_id,
            "status": effective_status,
            "duration_minutes": s.duration_minutes,
            "expires_at": s.expires_at.isoformat(),
            "started_at": s.started_at.isoformat() if s.started_at else None,
            "submitted_at": s.submitted_at.isoformat() if s.submitted_at else None,
            "auto_submitted": s.auto_submitted,
            "corrected": s.id in corrected_ids,
            "score_pct": result.score_pct if result else None,
            "correct_count": result.correct_count if result else None,
            "total_questions": result.total_questions if result else None,
            "time_taken_seconds": result.time_taken_seconds if result else None,
            # A browser is holding this paper right now — what a trainer asked
            # "why can't I get in?" needs to see before releasing it.
            "held": bool(s.active_device) and s.status == "in_progress"
                    and not session_claim.is_stale(s.last_seen_at, now),
            "held_minutes_ago": (max(0, int((now - as_utc(s.last_seen_at)).total_seconds() // 60))
                                 if s.last_seen_at else None),
            # When this coder's wrong-answer review stops showing; None while
            # results are not released to them.
            "review_until": until.isoformat() if until else None,
        })

    # The bar this paper was judged against, so the screen colours scores
    # against the real mark instead of a hardcoded 80/90 that may belong to a
    # different assessment entirely.
    assessment = paper
    pass_threshold = float(assessment.pass_threshold) if (
        assessment and assessment.pass_threshold) else 90.0

    status_counts = {
        "pending": 0,
        "in_progress": 0,
        "submitted": 0,
        "expired": 0,
        "auto_submitted": 0,
    }
    for raw_status, expires_at in db.query(
        AssessmentSession.status, AssessmentSession.expires_at
    ).filter(AssessmentSession.assessment_id == assessment_id).all():
        effective = "expired" if (
            raw_status == "pending" and expires_at is not None
            and now > as_utc(expires_at)
        ) else raw_status
        if effective in status_counts:
            status_counts[effective] += 1

    return {
        "assessment_id": assessment_id,
        "pass_threshold": pass_threshold,
        "sessions": rows,
        "total": total,
        "page": page or 1,
        "page_size": page_size,
        "status_counts": status_counts,
        "results": _release_state(paper, status_counts),
    }


def _release_state(paper, status_counts: dict) -> dict:
    """Whether coders can see their results, and how many have submitted."""
    submitted = status_counts.get("submitted", 0) + status_counts.get("auto_submitted", 0)
    return {
        "on_submit": bool(paper and paper.show_results_to_coder),
        "released_at": (paper.results_released_at.isoformat()
                        if paper and paper.results_released_at else None),
        "released_by": paper.results_released_by if paper else None,
        "submitted": submitted,
        "not_submitted": sum(status_counts.values()) - submitted,
        "review_days": assessment_release.REVIEW_DAYS,
    }


class ResultsRelease(BaseModel):
    trainer_name: str = ""


def _paper_or_404(assessment_id: int, db: Session) -> GeneratedAssessment:
    paper = db.query(GeneratedAssessment).filter(
        GeneratedAssessment.id == assessment_id).first()
    if not paper:
        raise HTTPException(status_code=404, detail="Assessment not found")
    return paper


def _counts(assessment_id: int, db: Session) -> dict:
    rows = db.query(AssessmentSession.status, func.count(AssessmentSession.id)).filter(
        AssessmentSession.assessment_id == assessment_id).group_by(AssessmentSession.status).all()
    out = {"submitted": 0, "other": 0}
    for st, n in rows:
        out["submitted" if st in assessment_release.SUBMITTED else "other"] += n
    return out


@router.post("/{assessment_id}/release-results")
def release_results(assessment_id: int, payload: ResultsRelease, db: Session = Depends(get_db)):
    """
    Let everyone who has submitted see their score and the questions they got
    wrong, with the correct answers. Never waits for the whole batch: anyone
    submitting afterwards sees theirs on submitting. No passphrase, as for the
    other access actions; the trainer's name is logged.
    """
    paper = _paper_or_404(assessment_id, db)
    now = datetime.now(timezone.utc)
    paper.results_released_at = now
    paper.results_released_by = (payload.trainer_name or "").strip() or "Trainer"
    c = _counts(assessment_id, db)
    session_events.record(
        db, "assessment", assessment_id, "results-release", actor=payload.trainer_name,
        details=(f"Results released to {c['submitted']} submitted"
                 f" ({c['other']} not yet submitted). Review open for "
                 f"{assessment_release.REVIEW_DAYS} days."))
    db.commit()
    return {"released_at": now.isoformat(), "released_by": paper.results_released_by,
            "submitted": c["submitted"], "not_submitted": c["other"]}


@router.post("/{assessment_id}/withdraw-results")
def withdraw_results(assessment_id: int, payload: ResultsRelease, db: Session = Depends(get_db)):
    """
    Hide results again, at once — the score and the review. Also turns off
    "release on submit", since a trainer withdrawing means nobody should see
    them, however they were released.
    """
    paper = _paper_or_404(assessment_id, db)
    paper.results_released_at = None
    paper.results_released_by = None
    was_on_submit = bool(paper.show_results_to_coder)
    paper.show_results_to_coder = False
    session_events.record(
        db, "assessment", assessment_id, "results-withdraw", actor=payload.trainer_name,
        details="Results withdrawn; coders no longer see their score or review."
                + (" Release on submit turned off." if was_on_submit else ""))
    db.commit()
    return {"withdrawn": True}


class ReleaseSession(BaseModel):
    released_by: str = ""


@router.post("/sessions/{session_id}/release")
def release_session(session_id: int, payload: ReleaseSession, db: Session = Depends(get_db)):
    """
    Let go of the browser holding this paper, so the coder can carry on from
    another one — a crashed machine, a different browser, cleared site data.

    Clears the hold and nothing else: answers saved so far and the time limit
    are untouched, so the coder resumes exactly where they were with the clock
    still running. Recorded in the audit log, because it is also how a second
    machine would be let in.
    """
    s = db.query(AssessmentSession).filter(AssessmentSession.id == session_id).first()
    if not s:
        raise HTTPException(status_code=404, detail="Assessment session not found")
    s.active_device = None
    s.last_seen_at = None
    session_events.record(
        db, "assessment", s.assessment_id, "release", actor=payload.released_by,
        session_id=s.id, person=s.coder_name, emp_id=s.employee_id,
        details="Released the browser holding the paper; answers and time limit unchanged.")
    db.commit()
    return {"released": True, "session_id": session_id}


class ReissueSession(BaseModel):
    reissued_by: str = ""


@router.post("/sessions/{session_id}/reissue")
def reissue_session(session_id: int, payload: ReissueSession, db: Session = Depends(get_db)):
    """
    New Assessment ID for this paper; the old one stops working at once.

    Answers, the clock and any result stay on the session. The start window
    (expires_at) is NOT extended — a reissue replaces a code, it does not give
    anyone more time.
    """
    from services.session_tokens import unique_token
    s = db.query(AssessmentSession).filter(AssessmentSession.id == session_id).first()
    if not s:
        raise HTTPException(status_code=404, detail="Assessment session not found")
    old = s.session_token
    s.session_token = unique_token(db, _make_token, "assessment_sessions", "session_token")
    s.active_device = None
    s.last_seen_at = None
    session_events.record(
        db, "assessment", s.assessment_id, "reissue", actor=payload.reissued_by,
        session_id=s.id, person=s.coder_name, emp_id=s.employee_id,
        details=f"New Assessment ID issued; the old ID {old} no longer works. Answers unchanged.")
    db.commit()
    return {"session_id": session_id, "old_token": old, "token": s.session_token}


class ReactivateSession(BaseModel):
    reactivated_by: str = ""


@router.post("/sessions/{session_id}/reactivate")
def reactivate_session(session_id: int, payload: ReactivateSession, db: Session = Depends(get_db)):
    """
    Give an unused, expired paper a fresh start window: the same Assessment ID
    and the same paper open again for SESSION_EXPIRY_HOURS from now (user,
    2026-12 — someone back from leave, without generating a new assessment).

    Only a paper nobody has started: a started or submitted paper is never
    reopened here, so this cannot become a quiet retake. Logged with the
    trainer's name; no passphrase, as release, reissue and add-late.
    """
    s = db.query(AssessmentSession).filter(AssessmentSession.id == session_id).first()
    if not s:
        raise HTTPException(status_code=404, detail="Assessment session not found")
    now = datetime.now(timezone.utc)
    lapsed = s.status == "expired" or (
        s.status == "pending" and s.expires_at is not None and now > as_utc(s.expires_at))
    started = s.started_at is not None or db.query(AssessmentResponse.id).filter(
        AssessmentResponse.session_id == s.id).first() is not None
    if started or s.status not in ("pending", "expired"):
        raise HTTPException(status_code=409,
                            detail="This paper has been started, so it cannot be reactivated.")
    if not lapsed:
        raise HTTPException(status_code=409, detail="This Assessment ID has not expired.")
    s.status = "pending"
    s.expires_at = now + timedelta(hours=SESSION_EXPIRY_HOURS)
    s.active_device = None
    s.last_seen_at = None
    session_events.record(
        db, "assessment", s.assessment_id, "reactivate", actor=payload.reactivated_by,
        session_id=s.id, person=s.coder_name, emp_id=s.employee_id,
        details=f"Expired Assessment ID reopened for {SESSION_EXPIRY_HOURS} hours; same ID and paper.")
    db.commit()
    return {"session_id": s.id, "status": s.status, "expires_at": s.expires_at.isoformat()}


class AddPeople(BaseModel):
    coders: List[CoderItem]
    added_by: str = ""


@router.post("/{assessment_id}/sessions/add")
def add_late_people(assessment_id: int, payload: AddPeople, db: Session = Depends(get_db)):
    """
    Add someone who was missed, after the papers were generated. Each gets a
    paper drawn from this assessment's own questions and an Assessment ID;
    nobody else's paper or code changes. See services/assessment_late.
    """
    from services.assessment_late import add_people
    out = add_people(db, assessment_id, [c.dict() for c in payload.coders])
    for a in out["added"]:
        session_events.record(
            db, "assessment", assessment_id, "add", actor=payload.added_by,
            session_id=a["session_id"], person=a["coder_name"], emp_id=a["employee_id"],
            details=f"Added late with a {a['questions']}-question paper drawn from this assessment's questions.")
    db.commit()
    return out


@router.delete("/{assessment_id}/sessions")
def delete_sessions(assessment_id: int,
                    deleted_by: str = Query(default="Trainer"),
                    _: None = Depends(require_passphrase),
                    db: Session = Depends(get_db)):
    """
    Delete every issued code for an assessment — only before anyone has started.

    Refusing only once someone had SUBMITTED left a live sitting deletable: with
    people mid-paper and nobody finished, the codes and every answer saved so far
    vanished. So any sign of a start refuses it — a status past pending, a start
    time, or a saved answer, because each is one flag and any can be stale.
    Codes that lapsed unused are not starts and may still be deleted.
    Passphrase-gated like deleting the assessment itself, and logged in the
    access activity list, which outlives the sessions it records.
    """
    in_assessment = AssessmentSession.assessment_id == assessment_id
    ids = db.query(AssessmentSession.id).filter(in_assessment)
    issued = ids.count()
    if not issued:
        raise HTTPException(status_code=404, detail="No sessions to delete for this assessment")

    started = db.query(AssessmentSession.id).filter(
        in_assessment,
        # "expired" is written only to codes whose start window lapsed UNUSED
        # (assessment_scoring), so it is not a start; a timed-out sitting
        # becomes submitted.
        or_(AssessmentSession.status.notin_(("pending", "expired")),
            AssessmentSession.started_at.isnot(None)),
    ).count()
    answered = db.query(AssessmentResponse.session_id).filter(
        AssessmentResponse.session_id.in_(ids)).distinct().count()
    graded = db.query(AssessmentResult.session_id).filter(
        AssessmentResult.session_id.in_(ids)).distinct().count()
    blocking = max(started, answered, graded)
    if blocking:
        raise HTTPException(
            status_code=409,
            detail=(f"Cannot delete — {blocking} of {issued} people have already started "
                    "this assessment. Deleting would remove their paper and every answer "
                    "saved so far. Sessions can be deleted only before anyone starts."),
        )
    db.query(AssessmentSession).filter(in_assessment).delete(synchronize_session=False)
    session_events.record(
        db, "assessment", assessment_id, "delete-sessions", actor=deleted_by,
        details=f"Deleted all {issued} issued codes before anyone started.")
    db.commit()
    return {"deleted": True, "sessions": issued}


@router.get("/{assessment_id}/session-events")
def assessment_session_events(assessment_id: int, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
         db: Session = Depends(get_db)):
    """Who was released, reissued, added or joined on this assessment, newest first (paged)."""
    return session_events.recent(db, "assessment", assessment_id, limit=limit, offset=offset)
