# CR-025-Dec — No results workbook for coders or auditors

**Month: December 2026**

| | |
|---|---|
| **Commit** | `82d5d6b` |
| **Kind** | C (backend and frontend). No schema change |
| **Module** | PracticeLab coder results screen; Auditor results screen |
| **Score impact** | None |
| **Order** | After CR-024-Dec; **frontend first is safe** (the button goes; the routes can follow) |
| **Decided by** | The user, 2026-12-17 |

The coder and auditor results screens carried **Export to Excel**, downloading the answer key against their own work. A file outlives the 3-day view window and travels by email. Both buttons and both routes are removed.

| | Before | After |
|---|---|---|
| Coder results screen | Export to Excel | No button |
| Auditor results screen | Export to Excel | No button |
| `GET /practicelab/practice-sessions/by-token/{token}/review/export` | Workbook once released | 404 |
| `GET /auditor/sessions/by-token/{token}/review/export` | Workbook once released | 404 |
| Trainer's per-session workbook (batch Review) | — | Unchanged |

This withdraws the coder export route listed in `CR-001.md`.

## Verified

Tests now assert both routes answer 404 and the trainer's copies still download. Checked in the browser: neither screen shows the button.

## IT action

- **Same Python backend:** `git am code.patch`, deploy.
- **Rebuilt backend:** remove the two routes; then `frontend.patch`.
- **Smoke:** `smoke_deployed.py` checks both routes answer 404.
