# CR-018-Dec — Auditor reports aligned with PracticeLab

**Month: December 2026**

| | |
|---|---|
| **Commit** | `de8af57` |
| **Kind** | C (backend and frontend). No schema change |
| **Module** | Auditor analytics, auditor batch and person PDFs, auditor Excel |
| **Score impact** | None — Audit Scores unchanged; the pass rate counts people |
| **Order** | After CR-017-Dec; backend first |
| **Decided by** | The user, 2026-12 |

| | Before | After |
|---|---|---|
| Pass rate | Counted sessions: an auditor in a three-cycle batch counted three times | Each auditor once, on their Audit Score |
| Auditor verdict | READY / ON TRACK / NEEDS COACHING / AT RISK | PASS / FAIL against the pass mark, as the coder report |
| Batch PDF | Detection, clean, opportunity, over-call tiles | Passed · Failed · Audit Score · Accuracy (DPO), detail as small boxes; missed codes with descriptions |
| Batch Excel | Summary, Chart Results, Findings Detail | Adds **Auditor Scores**, one row per auditor |
| E/M audits | E/M level counted inside procedures | E/M code its own DPO element |
| Procedure element | "PCS Score" / "Procedures (CPT)" | "Procedure"; "(PCS)" / "(CPT)" only where both appear |

## Verified

`tests/test_auditor_reports_alignment.py` (6) plus updated auditor analytics and export tests. Full suite passes at this commit.

## IT action

- **Same Python backend:** `git am code.patch`, deploy.
- **Rebuilt backend:** count the pass rate per auditor; the report layouts above; then `frontend.patch`.
