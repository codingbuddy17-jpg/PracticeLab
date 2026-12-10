"""
How long a submitted access code keeps opening (user, 2026-12).

A PracticeLab or Auditor code that has been submitted becomes a read-only
record of the person's own work. It stays open for VIEW_DAYS after that
person's submission and then stops opening altogether: an old code is
otherwise a permanent copy of the answer key, valid long after the charts are
reused for another batch. Results stay stored and every trainer view, report
and export is unaffected; only the person's code stops working.

Deliberately simple, at the user's request: a fixed window, counted from the
person's own submission, and nothing (reissue included) restarts it.
Assessments are not covered — a submitted assessment code never shows the
questions or answers, only the mark.
"""
from datetime import datetime, timedelta
from typing import Optional, Union

from fastapi import HTTPException

from services.timeutil import as_utc, utc_now

VIEW_DAYS = 3

ENDED = "This session has ended. Contact your trainer."


def _parse(value: Union[datetime, str, None]) -> Optional[datetime]:
    # Raw SQL on SQLite hands back the CURRENT_TIMESTAMP text, not a datetime.
    if value is None or isinstance(value, datetime):
        return as_utc(value)
    try:
        return as_utc(datetime.fromisoformat(str(value).replace("Z", "+00:00")))
    except ValueError:
        return None


def view_ended(status: Optional[str], submitted_at, now: Optional[datetime] = None) -> bool:
    """True once a submitted session is past its viewing window.

    A submitted session with no recorded submission time is treated as ended:
    there is no way to tell how old it is, and failing open is what this rule
    exists to stop.
    """
    if status != "submitted":
        return False
    sub = _parse(submitted_at)
    if sub is None:
        return True
    return (now or utc_now()) >= sub + timedelta(days=VIEW_DAYS)


def assert_view_open(status: Optional[str], submitted_at) -> None:
    """Refuse (410 Gone) a person's code once its viewing window has passed."""
    if view_ended(status, submitted_at):
        raise HTTPException(status_code=410, detail=ENDED)
