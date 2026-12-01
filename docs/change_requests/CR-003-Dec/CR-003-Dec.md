# CR-003-Dec — Coder and auditor parity; exports, reports and analytics standardised

**Month: December 2026**

| | |
|---|---|
| **Commit** | `64dc6f8` |
| **Kind** | C+D (backend, frontend, schema) |
| **Module** | Coder and auditor session screens and results; trainer review screens; every Excel export; every performance PDF; auditor analytics |
| **Score impact** | None. Display, exports and visibility only (scoring changes are CR-002-Dec) |
| **Schema** | `audit_chart_drafts.flagged`, `audit_batches.use_dpo`, both `BOOLEAN NOT NULL DEFAULT FALSE`, added automatically at startup |
| **Apply** | After CR-002-Dec. Backend first, then `frontend.patch`. The full route and field list is in `openapi.diff.txt` |

This CR came out of a side-by-side review of the coder and auditor modules (screens, results, all 18 exports, all PDFs). It is shipped as one CR because the parity work and the export work change the same functions in about fifteen files.

## 1. Session screens (coder and auditor)

- **Shared pieces** (`components/SessionShell.tsx`): one set of status icons, progress bar, chart list, pre-submit rows, "Your work is saved" card and submitted card. Each module keeps its own colours and work area.
- **The auditor screen now has:**
  - autosave every 3 minutes, as the coder screen does;
  - an optional chart **Flag** that is never scored (`flagged`), shown to the trainer;
  - a sidebar pinned to the window.
- **The auditor submit rule is unchanged:** every section still needs a verdict.

## 2. Results the person sees

1. **Release gating.** An auditor's results, including the session summary, are returned only once the trainer releases them (`show_results_to_auditor`). Before this, the submit response carried the summary regardless.
2. **Accuracy (DPO) switch per audit batch** (`use_dpo`, off by default), the same as PracticeLab's batch switch:
   - It is set when the batch is created and can be changed on the batch page (`PATCH /auditor/batches/{id}/dpo`).
   - When off, every DPO key is removed from what the auditor receives.
   - DPO is always calculated, because it is part of the Audit Score.
3. **Coder results show Accuracy (DPO)** per chart when the batch has DPO on (Diagnosis / POA / Procedure with pooled basis).
4. **The auditor's review uses the coder's format** (`services/audit_review.py`, rendered by `SubmissionReview`):
   - every claim line, with errors open and correct lines folded;
   - code descriptions;
   - columns "Should read / You left it as".

   A corrected line and an untouched correct line both read Correct, so the auditor never learns how many errors a chart carried.
5. **Typed notes and queries.** What the person typed (coder notes or physician query; auditor notes and query) is shown on their results and in every linked export.
6. **Matching figures.** The headline Audit Score, the configured pass mark and Accuracy (DPO) are the same on the auditor's results and on the trainer's session review.
7. **Trainer-only details are stripped** from everything the auditor receives (a planted error's origin, and the coder count behind an observed error).

## 3. Excel exports

- **One layout for every workbook** (`excel_style.standard_sheet` / `retitle`):
  - title on row 1, a reading note on row 2, headings on row 3 (frozen and filtered);
  - sheet names with spaces;
  - NA instead of blank or 0.

  The answer-key file is excluded, because it is also the upload template.
- **PracticeLab batch results workbook, rebuilt:**
  - components labelled with what they are out of ("DRG points (of 40)");
  - NA for a component that never applied;
  - numeric pass rates with their basis;
  - a Review sheet using the classified review lines, including extra codes;
  - coder notes on each chart row.
- **New exports:** auditor session review workbook (trainer and auditor versions), auditor session PDF, audit batch list, and a combined PracticeLab analytics workbook (one sheet per tab, built from the per-tab exports, which remain).
- **Button labels** read "Export to Excel" or "PDF report" everywhere.

## 4. PDF reports

- **Auditor PDFs** use the coder module's verdict scales and state their pass mark:
  - a person: READY / ON TRACK / NEEDS COACHING / AT RISK
  - a batch: STRONG / ACCEPTABLE / BELOW TARGET / CRITICAL
- **Auditor PDFs gain:** an Accuracy (DPO) breakdown by section, a team benchmark, Performed Well / Needs Improvement, Most Missed Codes with descriptions, and Topic Performance.
- **Coder PDF:** the DPO breakdown now includes POA and each element's pooled basis.
- **Closing Summary on both** (`services/performance_summary.py`), 4–6 sentences: overall standing, strengths, areas to improve with the guideline to revisit, real gaps, weakest topics, most-missed codes.

  It is written from the report's own figures by rules, not by an AI service: no external call, no key, the same result for the same data.
- **Wording:** "Review Score" is renamed **Accuracy (DPO)** everywhere.

## 5. Auditor analytics

New **Topics** and **Matrix** tabs (and workbook sheets), matching PracticeLab's.

## Verified

- Full suite **2,914 passed**; API contract check, specialty sync, frontend build and boot check pass.
- New tests: `test_auditor_session_parity.py`, `test_export_layout.py`, `test_performance_summary.py`, `test_specialty_flow.py` (DPO and notes).
- Tests reading export **content** go through `tests/xlsx_layout.py`, which strips the title rows, so they keep testing what a file says; `test_export_layout.py` checks the layout itself.
- Every changed screen, export and PDF was rendered from a running copy and checked visually.

## IT action

- **Same Python backend:** `git am code.patch` and deploy. The two columns are added at startup; check the deploy log for `Migration DDL failed`.
- **Rebuilt backend:**
  1. Add the two columns.
  2. Implement the routes and response changes in `openapi.diff.txt` and the rules in sections 2–4.
  3. Then `git apply frontend.patch`.

  The frontend calls the new routes, so the backend comes first.
