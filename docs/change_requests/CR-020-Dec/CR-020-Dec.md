# CR-020-Dec — Reactivate an expired assessment code

**Month: December 2026**

| | |
|---|---|
| **Commit** | `5a828f7` |
| **Kind** | C (backend and frontend). No schema change |
| **Module** | Assessment Sessions screen |
| **Score impact** | None |
| **Order** | After CR-019-Dec; backend first |
| **Decided by** | The user, 2026-12-10 |

For someone back from leave, without generating a new assessment.

| | |
|---|---|
| Where | **Reactivate** under "Expired" on the Sessions screen |
| Who qualifies | A paper nobody has started (no start time, no saved answer). Started or submitted papers are refused (409), so this cannot become a retake |
| What happens | After a confirmation: the **same Assessment ID and the same paper** open again for **8 hours from the click**. The time limit starts only when they begin |
| Passphrase | None; the trainer's name is logged as "Reactivated" in the access activity list (as release, reissue, add-late) |

**Fixed with it:** a code the expiry sweep had marked expired gave a server error (500) when opened or started, instead of "This assessment session has expired". It now answers 410.

## API

New `POST /assessment/sessions/{session_id}/reactivate`, body `{reactivated_by}`; returns `{session_id, status, expires_at}`. 404 unknown, 409 started or not expired.

## Verified

`tests/test_assessment_reactivate.py` (6): reactivated for 8 hours and startable; a pending code past its window counts as expired; an unexpired code refused; a started paper refused; 404; a swept expired code answers 410. Each rule broken on purpose failed a test. Driven in the browser.

## IT action

- **Same Python backend:** `git am code.patch`, deploy.
- **Rebuilt backend:** the route above; GET and start of a take code answer 410 for status `expired`; then `frontend.patch`.
- **Smoke:** `smoke_deployed.py` checks the route answers its own 404.
