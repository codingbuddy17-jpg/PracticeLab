# CR-006-Dec — Auditor Matrix tab bounded for large batches

**Month: December 2026**

| | |
|---|---|
| **Commit** | `73fa587` |
| **Kind** | A (frontend only) |
| **Module** | Auditor analytics, Matrix tab |
| **Score impact** | None. Display only |
| **Decided by** | The user's standing rule (2026-12): build for the batch size |

## Change

The Matrix tab drew one row per auditor with no limit, so on a batch of hundreds the page grew with the batch. Now:
- **Search:** past a dozen auditors, a search box appears.
- **Paging:** rows show a page at a time, with "show more".
- **No hook below an early return:** hooks sit above the screen's early return (React error #310).

## IT action

- **Same Python backend:** `git am code.patch`.
- **Rebuilt backend:** `git apply frontend.patch`. No backend work.
