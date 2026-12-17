# CR-024-Dec — Release PracticeLab and Auditor results after the batch

**Month: December 2026**

| | |
|---|---|
| **Commit** | `cf164fe` |
| **Kind** | C (backend and frontend). **Schema: 4 columns** (2 on `batches`, 2 on `audit_batches`), added at startup |
| **Module** | PracticeLab batch screen; Auditor batch screen; the coder and auditor results screens |
| **Score impact** | None |
| **Order** | After CR-023-Dec (shares its Release button); backend first |
| **Decided by** | The user, 2026-12-17 |

The same control as Assessment (CR-023-Dec), one shared component.

| Module | Where |
|---|---|
| PracticeLab | Practice Sessions card. Before codes exist: the checkbox **Release results on submit**. After: **Release results** with "N submitted · M not yet", or "✓ Released <date> · Withdraw" |
| Auditor | Access code distribution card, beside Add auditor and Copy all. Batch creation's checkbox renamed **Release results on submit** |

| Rule | |
|---|---|
| Release | Any time after the first submission, also on a **closed** batch. Absent people never hold it back |
| Late submitter after a release | Sees results on submitting |
| What is shown | Exactly what "on submit" showed: score and the full review (DPO only where the batch shows it) |
| 3-day reopen window (CR-016-Dec) | Counts from the **later** of submission and release, so it cannot close before results arrive. Unreleased batches unchanged |
| Withdraw | Hides results at once, however released: clears the release and every session's on-submit flag, in one statement per batch |
| Answer-key edit warning | Counts results visible through a release too |
| Logging | "Results released" / "Results withdrawn" with the trainer's name. No passphrase |

## API

See `openapi.diff.txt`: four new routes; a `results` block on the PracticeLab sessions list and the Auditor batch detail.

## Verified

`tests/test_results_release_batches.py` (13). Eight rules broken on purpose, each failed a test; withdraw counted at one statement per batch. Driven in the browser.

## IT action

- **Same Python backend:** `git am code.patch`, deploy; check the logs for `Migration DDL failed`.
- **Rebuilt backend:** the four columns, the routes and fields in `openapi.diff.txt`, and the visibility and window rules above; then `frontend.patch`.
- **Smoke:** `smoke_deployed.py` checks the four routes answer their own 404.
