"""
Reissuing a session's access code.

A code is the whole credential, so a code that has been shared, posted in a
chat or lost has to be replaceable without losing the work behind it. Reissue
gives the session a NEW code in the module's own format and the old one stops
working at once; everything else — answers, drafts, the clock, results — stays
on the session, because they hang off the session id, not the code. The browser
hold is cleared too, since whoever held the old code is exactly who is being
shut out.

`unique_tokens` is the batch form, for generating a whole batch's codes at
once: candidates are checked against the table in one query per few hundred,
not one per person, so a batch of 1,000 costs what a batch of 10 does.
"""
from typing import Callable, List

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


# Codes checked per query: well inside any database's parameter limit.
_CHUNK = 500


def unique_tokens(db: Session, make: Callable[[], str], table: str, column: str, n: int) -> List[str]:
    """
    `n` distinct fresh codes from `make`, none already carried by a row of
    `table`. Collisions are rare (millions of codes per format), so this is
    normally one query per 500 codes; a collision is redrawn and rechecked.
    """
    if n <= 0:
        return []
    chosen: List[str] = []
    seen = set()
    for _ in range(20):
        want = n - len(chosen)
        if want == 0:
            return chosen
        batch = []
        while len(batch) < want:
            c = make()
            if c not in seen:
                seen.add(c)
                batch.append(c)
        taken = set()
        for i in range(0, len(batch), _CHUNK):
            part = batch[i:i + _CHUNK]
            names = ", ".join(f":t{j}" for j in range(len(part)))
            rows = db.execute(text(f"SELECT {column} FROM {table} WHERE {column} IN ({names})"),
                              {f"t{j}": v for j, v in enumerate(part)}).fetchall()
            taken.update(r[0] for r in rows)
        chosen.extend(c for c in batch if c not in taken)
    if len(chosen) == n:
        return chosen
    raise HTTPException(500, "Could not generate unique access codes. Please retry.")
