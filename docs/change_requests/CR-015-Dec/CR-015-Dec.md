# CR-015-Dec — Submitted codes stop opening after 3 days

**Month: December 2026**

| | |
|---|---|
| **Commit** | `9639c43` |
| **Kind** | B (backend only). No schema change |
| **Module** | PracticeLab and Auditor access codes |
| **Score impact** | None |
| **Order** | After CR-014-Dec |
| **Decided by** | The user, 2026-12 |

| | Before | After |
|---|---|---|
| A submitted PracticeLab or Auditor code | Opened forever, showing the person's work and the key it was graded against | Opens for **3 days** after that person's submission, then answers 410 "This session has ended. Contact your trainer." |
| Unsubmitted code | Opens | Unchanged |
| Trainer screens, reports, exports | — | Unchanged; results stay stored |
| Reissue | — | Does not restart the 3 days |
| Assessment codes | — | Not covered: a submitted assessment shows only the mark |

Covered routes: PracticeLab session by token, its results, its review export; Auditor session by token and review export. The rule is one function, `services/session_view_window.py` (`VIEW_DAYS = 3`).

## Verified

`tests/test_session_view_window.py` (5): the rule, within and after the window for PracticeLab, an unsubmitted code unaffected, Auditor after the window. Full suite passes at this commit.

## IT action

- **Same Python backend:** `git am code.patch`, deploy.
- **Rebuilt backend:** refuse those routes with 410 once `submitted_at + 3 days` has passed (a submitted row with no time counts as ended).
