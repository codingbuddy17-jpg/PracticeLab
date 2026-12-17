# CR-022-Dec — E/M totals stored and judged as the same whole number

**Month: December 2026**

| | |
|---|---|
| **Commit** | `5407d58` |
| **Kind** | B (backend only). No schema change |
| **Module** | PracticeLab grading: E/M and ED Profee |
| **Score impact** | **Yes, small:** a stored E/M total moves by under 1 point; only a coder right at the pass mark can change PASS/FAIL |
| **Order** | After CR-021-Dec; then Re-score (E/M) once |
| **Decided by** | The user, 2026-12-17 |

## The fault

`practice_results.total_score` is an INTEGER column. E/M stored its total with one decimal (89.6), which PostgreSQL rounded to 90 on write, while PASS/FAIL had already been decided on 89.6. So a coder could show 90 and FAIL against a 90 pass mark, and a Re-score compared the stored 90 with 89.6, found a difference every time and never settled ("2 to change" after every Apply).

## The rule

An E/M or ED Profee total is rounded **half-up to a whole number** before it is stored and before PASS/FAIL is decided: 88.3 → 88, 89.5 → 90. The same rounding every other specialty already uses (`grading_engine._half_up`).

| Case | Stored before | PASS/FAIL judged on | After |
|---|---|---|---|
| Missed one of two diagnoses | 88 (written 88.3) | 88.3 | 88, judged on 88 |
| Raw 89.6, pass mark 90 | 90, FAIL | 89.6 | 90, PASS |

## Verified

`tests/test_em_scoring_rules.py::test_the_total_is_a_whole_number_and_a_rescore_settles` (E/M and ED Profee): stores 88, and a Re-score preview then shows 0 to change. Fails without the fix. Full suite passes.

## IT action

- **Same Python backend:** `git am code.patch`, deploy, then **Scoring Config → E/M → Re-score**: Preview, Apply. A second Preview must show 0 to change.
- **Rebuilt backend:** round the E/M total half-up to a whole number before saving it and before PASS/FAIL. Check: a coder missing one of two diagnoses scores 88.3 and must store 88.
