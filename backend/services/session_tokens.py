"""
Reissuing a session's access code.

A code is the whole credential, so a code that has been shared, posted in a
chat or lost has to be replaceable without losing the work behind it. Reissue
gives the session a NEW code in the module's own format and the old one stops
working at once; everything else — answers, drafts, the clock, results — stays
on the session, because they hang off the session id, not the code. The browser
hold is cleared too, since whoever held the old code is exactly who is being
shut out.

Generation at batch creation is deliberately left alone: this is only the
replacement path, and it checks uniqueness against the table before use.
"""
from typing import Callable

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session


def unique_token(db: Session, make: Callable[[], str], table: str, column: str) -> str:
    """A fresh code from `make` that no row of `table` already carries."""
    for _ in range(20):
        candidate = make()
        hit = db.execute(text(f"SELECT 1 FROM {table} WHERE {column}=:t"),
                         {"t": candidate}).fetchone()
        if not hit:
            return candidate
    raise HTTPException(500, "Could not generate a unique access code. Please retry.")
