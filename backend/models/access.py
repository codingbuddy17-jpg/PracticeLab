"""
How people get into their work: the management actions a trainer takes on a
session (release a browser, reissue a code, add someone late) and, later, the
join link. Shared by all three modules, so one screen and one export can show
everything that happened to a batch's codes.
"""
from sqlalchemy import Column, DateTime, Index, Integer, String, Text, func

from database import Base


class SessionEvent(Base):
    """
    Append-only. One row per management action on a coder's, auditor's or
    candidate's session — who did it, to whom, and why it mattered.

    `module` is practicelab / auditor / assessment; `batch_id` is that
    module's own batch (for assessment, the generated assessment's id), so
    the pair is what a screen filters on.
    """

    __tablename__ = "session_events"

    id = Column(Integer, primary_key=True)
    module = Column(String(20), nullable=False)
    batch_id = Column(Integer, nullable=False)
    session_id = Column(Integer, nullable=True)
    # The join window an event happened under (join link events only), so a
    # window's counts are exact rather than "everything since a timestamp".
    window_id = Column(Integer, nullable=True, index=True)
    person = Column(Text, nullable=True)
    emp_id = Column(String(50), nullable=True)
    action = Column(String(40), nullable=False)
    actor = Column(Text, nullable=True)
    details = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (Index("ix_session_events_batch", "module", "batch_id"),)

