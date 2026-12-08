"""
Writing and reading the session management log (models.access.SessionEvent).

Every trainer action that changes who can get into a session — releasing a
browser, reissuing a code, adding someone late — goes through `record`, so
the batch screen's activity list and its export read one source.
"""
from typing import List, Optional

from sqlalchemy.orm import Session

from models import SessionEvent

MODULES = ("practicelab", "auditor", "assessment")


def record(db: Session, module: str, batch_id: int, action: str, *,
           actor: Optional[str] = None, session_id: Optional[int] = None,
           person: Optional[str] = None, emp_id: Optional[str] = None,
           details: Optional[str] = None,
           window_id: Optional[int] = None) -> SessionEvent:
    """Add one event to the session; the caller commits with its own change."""
    assert module in MODULES, module
    ev = SessionEvent(module=module, batch_id=batch_id, action=action,
                      actor=((actor or "").strip() or "Trainer"),
                      session_id=session_id, person=person,
                      emp_id=(emp_id or None), details=details, window_id=window_id)
    db.add(ev)
    return ev


def recent(db: Session, module: str, batch_id: int, *, limit: int = 50,
           offset: int = 0) -> dict:
    """A page of a batch's events, newest first, with the count of all of them."""
    q = db.query(SessionEvent).filter(SessionEvent.module == module,
                                      SessionEvent.batch_id == batch_id)
    total = q.count()
    rows: List[SessionEvent] = (q.order_by(SessionEvent.id.desc())
                                .offset(offset).limit(limit).all())
    return {"total": total, "events": [{
        "id": e.id, "action": e.action, "actor": e.actor,
        "session_id": e.session_id, "person": e.person, "emp_id": e.emp_id,
        "details": e.details,
        "at": e.created_at.isoformat() if e.created_at else None,
    } for e in rows]}
