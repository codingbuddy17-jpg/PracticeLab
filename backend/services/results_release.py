"""
Releasing results to coders and auditors after the fact (CR-024-Dec).

Each PracticeLab and Auditor batch has always had a switch chosen when its
codes were issued: show results on submit, or never. Nothing could change it
afterwards. A trainer can now release a batch's results at any time — usually
once the work is done, never waiting on absentees — and withdraw them again.

Two inputs decide what a person sees, and this module is where they meet:

* on_submit   — the issue-time switch, unchanged ("Release on submit").
* released_at — when the trainer pressed Release results; None if not.

The 3-day viewing window on a submitted code (services/session_view_window)
counts from the person's submission, as it always has, unless results were
released LATER: then it counts from the release, so a code cannot close before
the results it was waiting for arrive. Withdrawing does not touch the window;
it hides the results.
"""
from datetime import datetime
from typing import Optional, Union

from services.session_view_window import _parse

Stamp = Union[datetime, str, None]


def visible(on_submit, released_at: Stamp) -> bool:
    """Whether a submitted person may see their results."""
    return bool(on_submit) or released_at is not None


def view_start(on_submit, released_at: Stamp, submitted_at: Stamp) -> Stamp:
    """What the 3-day window counts from: submission, or a later release."""
    rel = _parse(released_at)
    if on_submit or rel is None:
        return submitted_at
    sub = _parse(submitted_at)
    return rel if sub is None else max(sub, rel)
