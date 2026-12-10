# CR-019-Dec — E/M and ED Profee errors in every error table

**Month: December 2026**

| | |
|---|---|
| **Commit** | `070dd5f` |
| **Kind** | B (backend only). No schema change |
| **Module** | PracticeLab E/M and ED Profee: batch PDF error tables, insights, analytics error views |
| **Score impact** | None |
| **Order** | After CR-018-Dec |
| **Decided by** | The user, 2026-12 ("all our reports should be similar") |

| | Before | After |
|---|---|---|
| E/M code errors in `grading_feedback` | None written: E/M feedback is free text, so it was skipped | Written in the same shape as IP and OP: E/M code and CPT as `CPT`, diagnoses as `PDx`/`SDx`; issues Missed, Wrong_Code, Wrong_Modifier, Over_coded |
| E/M batch PDF error tables, most-missed codes, insights | Empty | Filled |
| Coder's own feedback text | — | Unchanged |

Results graded before this commit have no rows until **Re-score on the E/M tab** (CR-016-Dec) is applied; that run fills them.

## Verified

`tests/test_em_error_tables.py` (8, E/M and ED Profee): a perfect chart writes no rows; errors written as IP/OP write them; insights carry them; a re-score rewrites them. With the merge removed, 6 fail. Full suite passes at this commit.

## IT action

- **Same Python backend:** `git am code.patch`, deploy, then Re-score on the E/M tab.
- **Rebuilt backend:** write E/M code errors to `grading_feedback` at grading time.
