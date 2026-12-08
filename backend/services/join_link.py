"""
The join link: a person opens one link for their batch, types their employee
ID and the PIN the trainer says in the room, and is shown THEIR OWN existing
access code.

An add-on for big batches, never a replacement. It only LOOKS UP a session
that already exists — it never creates, changes or reissues a code — so codes
are generated exactly as before and handing them out by hand keeps working
whenever the link has trouble. People without an employee ID use their code.

What protects it, in order:
  * the link carries a random link code, never the PIN, and both are new each
    time joining is opened, so a closed window's link and PIN are dead;
  * it is open only while the trainer leaves it open, and 12 hours at most;
  * the PIN is compared in constant time, and a window that collects too many
    wrong PINs stops answering until the trainer opens it again (new PIN);
  * every join and every refusal is logged with the browser that asked, and a
    second join for one employee ID from a different browser is flagged —
    the tell of someone fetching a colleague's code. The one-device lock on
    the session itself (services/session_claim) then refuses the second
    browser at the work, whichever got there first.
"""
import secrets
import string
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from models import (
    AssessmentSession, AuditBatch, AuditBatchAuditor, AuditSession, Batch, BatchStatus,
    GeneratedAssessment, JoinWindow, SessionEvent,
)
from services import session_events
from services.timeutil import as_utc

MODULES = ("practicelab", "auditor", "assessment")
OPEN_HOURS = 12
PIN_DIGITS = 6
# Wrong PINs one window tolerates before it stops answering. Reopening gives a
# new PIN and a fresh count, so a mistyping room costs the trainer one click.
MAX_WRONG_PINS = 25
ROUTE = {"practicelab": "/practice/", "auditor": "/audit/", "assessment": "/take-assessment/"}
_LINK_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # nothing to misread


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _norm(emp: Optional[str]) -> str:
    return (emp or "").strip().lower()


def _check_module(module: str) -> None:
    if module not in MODULES:
        raise HTTPException(404, "Unknown module")


def batch_label(db: Session, module: str, batch_id: int) -> Optional[dict]:
    """The batch's name and whether it can still be worked, or None if it does not exist."""
    if module == "practicelab":
        b = db.query(Batch).filter(Batch.id == batch_id).first()
        return b and {"name": b.name, "open": b.status == BatchStatus.OPEN}
    if module == "auditor":
        b = db.query(AuditBatch).filter(AuditBatch.id == batch_id).first()
        return b and {"name": b.name, "open": b.status == BatchStatus.OPEN}
    a = db.query(GeneratedAssessment).filter(GeneratedAssessment.id == batch_id).first()
    return a and {"name": a.assessment_name, "open": True}


def current_window(db: Session, module: str, batch_id: int) -> Optional[JoinWindow]:
    """The window open right now, if any (closed or past expiry is not open)."""
    w = (db.query(JoinWindow)
         .filter(JoinWindow.module == module, JoinWindow.batch_id == batch_id,
                 JoinWindow.closed_at.is_(None))
         .order_by(JoinWindow.id.desc()).first())
    if w and as_utc(w.expires_at) > _now():
        return w
    return None


def _close_all(db: Session, module: str, batch_id: int, by: str) -> None:
    now = _now()
    for w in db.query(JoinWindow).filter(JoinWindow.module == module,
                                         JoinWindow.batch_id == batch_id,
                                         JoinWindow.closed_at.is_(None)).all():
        w.closed_at, w.closed_by = now, by


def open_window(db: Session, module: str, batch_id: int, by: str) -> JoinWindow:
    """Open joining with a NEW link and PIN; any earlier window for the batch closes."""
    _check_module(module)
    label = batch_label(db, module, batch_id)
    if not label:
        raise HTTPException(404, "Batch not found")
    if not label["open"]:
        raise HTTPException(400, "The batch is closed — reopen it before opening joining.")
    by = (by or "").strip() or "Trainer"
    _close_all(db, module, batch_id, by)
    for _ in range(20):
        code = "".join(secrets.choice(_LINK_ALPHABET) for _ in range(10))
        if not db.query(JoinWindow.id).filter(JoinWindow.link_code == code).first():
            break
    else:
        raise HTTPException(500, "Could not open joining. Please retry.")
    w = JoinWindow(module=module, batch_id=batch_id, link_code=code,
                   pin="".join(secrets.choice(string.digits) for _ in range(PIN_DIGITS)),
                   opened_by=by, expires_at=_now() + timedelta(hours=OPEN_HOURS))
    db.add(w)
    db.flush()
    session_events.record(db, module, batch_id, "join-open", actor=by, window_id=w.id,
                          details=f"Joining opened for {OPEN_HOURS} hours with a new link and PIN.")
    db.commit()
    return w


def close_window(db: Session, module: str, batch_id: int, by: str) -> None:
    _check_module(module)
    by = (by or "").strip() or "Trainer"
    if current_window(db, module, batch_id):
        session_events.record(db, module, batch_id, "join-close", actor=by,
                              details="Joining closed; the link and PIN no longer work.")
    _close_all(db, module, batch_id, by)
    db.commit()


def _sessions_with_emp(db: Session, module: str, batch_id: int):
    """(employee-id expression, query) over sessions of the batch that carry one."""
    if module == "practicelab":
        return None
    if module == "auditor":
        return func.lower(func.trim(AuditSession.emp_id)), db.query(AuditSession).filter(
            AuditSession.batch_id == batch_id, func.coalesce(AuditSession.emp_id, "") != "")
    return func.lower(func.trim(AssessmentSession.employee_id)), db.query(AssessmentSession).filter(
        AssessmentSession.assessment_id == batch_id,
        func.coalesce(AssessmentSession.employee_id, "") != "")


def status(db: Session, module: str, batch_id: int) -> dict:
    """What the trainer's join panel shows: the open window and who has used it."""
    _check_module(module)
    w = current_window(db, module, batch_id)
    out = {"open": bool(w), "link_code": w.link_code if w else None,
           "pin": w.pin if w else None,
           "opened_by": w.opened_by if w else None,
           "opened_at": w.opened_at.isoformat() if (w and w.opened_at) else None,
           "expires_at": as_utc(w.expires_at).isoformat() if w else None}
    # People who can use the link at all: those whose session carries an employee ID.
    if module == "practicelab":
        row = db.execute(text(
            "SELECT COUNT(DISTINCT LOWER(TRIM(bc.emp_id))), "
            "(SELECT COUNT(DISTINCT coder_name) FROM practice_sessions WHERE batch_id=:b) "
            "FROM practice_sessions ps JOIN batch_coders bc "
            "ON bc.batch_id=ps.batch_id AND bc.coder_name=ps.coder_name "
            "WHERE ps.batch_id=:b AND COALESCE(bc.emp_id,'')<>''"), {"b": batch_id}).fetchone()
        with_emp, people = row[0] or 0, row[1] or 0
    else:
        expr, q = _sessions_with_emp(db, module, batch_id)
        with_emp = q.with_entities(func.count(func.distinct(expr))).scalar() or 0
        if module == "auditor":
            people = db.query(func.count(func.distinct(func.coalesce(
                func.nullif(AuditSession.emp_id, ""), AuditSession.auditor_name)))).filter(
                AuditSession.batch_id == batch_id).scalar() or 0
        else:
            people = db.query(func.count(AssessmentSession.id)).filter(
                AssessmentSession.assessment_id == batch_id).scalar() or 0
    # Counts for the window open now; with none open, for the most recent one.
    last = w or (db.query(JoinWindow).filter(JoinWindow.module == module,
                                             JoinWindow.batch_id == batch_id)
                 .order_by(JoinWindow.id.desc()).first())
    ev = db.query(SessionEvent).filter(SessionEvent.window_id == (last.id if last else -1))
    joined = ev.filter(SessionEvent.action.in_(("join", "join-again"))).with_entities(
        func.count(func.distinct(SessionEvent.session_id))).scalar() or 0
    refused = ev.filter(SessionEvent.action == "join-refused").count()
    flagged = ev.filter(SessionEvent.action == "join-again",
                        SessionEvent.details.like("%different browser%")).count()
    out.update({"people": people, "with_employee_id": with_emp,
                "without_employee_id": max(0, people - with_emp),
                "joined": joined, "not_joined": max(0, with_emp - joined),
                "refused": refused, "flagged": flagged})
    return out


def _find(db: Session, module: str, batch_id: int, emp: str):
    """(session id, token, name) for this employee ID in the batch; or an error text."""
    if module == "practicelab":
        rows = db.execute(text(
            "SELECT ps.id, ps.token, ps.coder_name FROM practice_sessions ps "
            "JOIN batch_coders bc ON bc.batch_id=ps.batch_id AND bc.coder_name=ps.coder_name "
            "WHERE ps.batch_id=:b AND LOWER(TRIM(bc.emp_id))=:e ORDER BY ps.id DESC"),
            {"b": batch_id, "e": emp}).fetchall()
        on_roster = db.execute(text(
            "SELECT 1 FROM batch_coders WHERE batch_id=:b AND LOWER(TRIM(emp_id))=:e"),
            {"b": batch_id, "e": emp}).fetchone()
        rows = [(r[0], r[1], r[2]) for r in rows]
    elif module == "auditor":
        rows = [(s.id, s.token, s.auditor_name) for s in db.query(AuditSession).filter(
            AuditSession.batch_id == batch_id,
            func.lower(func.trim(AuditSession.emp_id)) == emp).order_by(AuditSession.id.desc())]
        on_roster = db.query(AuditBatchAuditor.id).filter(
            AuditBatchAuditor.batch_id == batch_id,
            func.lower(func.trim(AuditBatchAuditor.emp_id)) == emp).first()
    else:
        rows = [(s.id, s.session_token, s.coder_name) for s in db.query(AssessmentSession).filter(
            AssessmentSession.assessment_id == batch_id,
            func.lower(func.trim(AssessmentSession.employee_id)) == emp)
            .order_by(AssessmentSession.id.desc())]
        on_roster = bool(rows)
    if not rows:
        return None, ("Your access code has not been issued yet — ask your trainer."
                      if on_roster else
                      "That employee ID is not on this batch. Check it, or ask your trainer for your code.")
    if len({r[2].strip().lower() for r in rows}) > 1:
        return None, "That employee ID belongs to more than one person here — ask your trainer for your code."
    return rows[0], None   # newest first: the latest cycle's code


def info(db: Session, link_code: str) -> dict:
    """What the join page shows before anything is typed. Never the PIN."""
    w = db.query(JoinWindow).filter(JoinWindow.link_code == (link_code or "").strip().upper()).first()
    if not w:
        raise HTTPException(404, "This join link is not valid. Use the access code your trainer gave you.")
    label = batch_label(db, w.module, w.batch_id) or {"name": "", "open": False}
    live = w.closed_at is None and as_utc(w.expires_at) > _now() and label["open"]
    return {"module": w.module, "batch_name": label["name"], "open": live}


def join(db: Session, link_code: str, emp_id: str, pin: str, device: str = "") -> dict:
    """Return the caller's own existing code, or refuse — and log either way."""
    w = db.query(JoinWindow).filter(JoinWindow.link_code == (link_code or "").strip().upper()).first()
    if not w:
        raise HTTPException(404, "This join link is not valid. Use the access code your trainer gave you.")
    emp = _norm(emp_id)
    device = (device or "")[:64]

    def refuse(code: int, why: str, log: bool = True):
        if log:
            session_events.record(db, w.module, w.batch_id, "join-refused", actor="join link",
                                  window_id=w.id, emp_id=(emp_id or "").strip()[:50] or None,
                                  details=f"{why} (browser {device[:8] or 'unknown'})")
            db.commit()
        raise HTTPException(code, why)

    label = batch_label(db, w.module, w.batch_id)
    if w.closed_at is not None or as_utc(w.expires_at) <= _now() or not (label and label["open"]):
        refuse(410, "Joining is closed for this batch. Use the access code your trainer gave you.", log=False)
    if not emp:
        refuse(400, "Enter your employee ID.", log=False)

    wrong = db.query(func.count(SessionEvent.id)).filter(
        SessionEvent.window_id == w.id, SessionEvent.action == "join-refused",
        SessionEvent.details.like("Wrong PIN%")).scalar() or 0
    if wrong >= MAX_WRONG_PINS:
        refuse(429, "Too many wrong PINs on this link. Ask your trainer for a new PIN.", log=False)
    if not secrets.compare_digest((pin or "").strip(), w.pin):
        refuse(403, "Wrong PIN. Check the PIN your trainer gave out.")

    found, why = _find(db, w.module, w.batch_id, emp)
    if not found:
        refuse(404, why)
    session_id, token, name = found

    earlier = db.query(SessionEvent).filter(
        SessionEvent.module == w.module, SessionEvent.batch_id == w.batch_id,
        SessionEvent.window_id == w.id,
        SessionEvent.action.in_(("join", "join-again")), SessionEvent.session_id == session_id).all()
    if earlier:
        other = device and any(device[:8] not in (e.details or "") for e in earlier)
        details = (f"Joined again from a different browser ({device[:8]}) — check this is the same person."
                   if other else f"Joined again from the same browser ({device[:8] or 'unknown'}).")
        action = "join-again"
    else:
        details, action = f"Shown their code via the join link (browser {device[:8] or 'unknown'}).", "join"
    session_events.record(db, w.module, w.batch_id, action, actor="join link",
                          window_id=w.id, session_id=session_id, person=name, emp_id=(emp_id or "").strip()[:50],
                          details=details)
    db.commit()
    return {"name": name, "token": token, "module": w.module,
            "path": ROUTE[w.module] + token}
