# CR-023-Dec — Release assessment results after the sitting

**Month: December 2026**

| | |
|---|---|
| **Commit** | `f90975e` |
| **Kind** | C (backend and frontend). **Schema: 2 columns** on `generated_assessments`, added at startup |
| **Module** | Assessment: Sessions tab, Generate tab, the coder's take screen |
| **Score impact** | None |
| **Order** | After CR-022-Dec; backend first |
| **Decided by** | The user, 2026-12-17 |

Two ways to show coders their results, both optional per assessment. Small batches given manual feedback need neither.

| | Where | When |
|---|---|---|
| **Release results on submit** | Generate tab (was "Show score to coder") | Each coder sees results on submitting |
| **Release results** | Sessions tab toolbar, beside the counts "N submitted · M not yet" | Any time after the first submission. Never waits for absent people |

**What a coder sees**, re-entering the same Assessment ID: their score and PASS/FAIL, then **Questions to review**: each question they got wrong or left unanswered, with its topic, their answer and the correct answer.

| Rule | |
|---|---|
| Score | Visible with no expiry |
| Wrong-question review | Open **3 days** from when results became visible (release, or their submission if later). Then "Review closed · score visible" |
| Late submitter after a release | Sees results on submitting |
| Answers | Shown as option text (options are shuffled per coder) |
| Voided questions | Left out |
| Trainer corrections and re-keys | Shown as they stand now |
| Still sitting | Nothing extra is sent to anyone mid-paper |
| Withdraw | Hides score and review at once; also turns "release on submit" off |
| Logging | "Results released" / "Results withdrawn" with the trainer's name in the access activity list. No passphrase |
| Unreleased | Exactly as today: "Your trainer will share your results" |

Trainer explanations (rationale) are deliberately not included.

## API

See `openapi.diff.txt`: two new routes, a `results` block on the sessions list, and `review`, `review_until`, `review_closed` on a submitted take.

## Verified

`tests/test_assessment_release_results.py` (13) plus `test_assessment_score_visibility.py`. Eight rules broken on purpose, each failed a test. Driven in the browser.

## IT action

- **Same Python backend:** `git am code.patch`, deploy; check the logs for `Migration DDL failed`.
- **Rebuilt backend:** the two columns, the routes and fields in `openapi.diff.txt`; then `frontend.patch`.
- **Smoke:** `smoke_deployed.py` checks both routes answer their own 404.
