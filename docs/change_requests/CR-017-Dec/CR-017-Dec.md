# CR-017-Dec — Reports: average-score pass rule, DPO switch, one layout

**Month: December 2026**

| | |
|---|---|
| **Commit** | `f704e9b` |
| **Kind** | C (backend and frontend) |
| **Schema** | New columns, added at startup: `batches.dpo_reports` (BOOLEAN, default TRUE); `grading_results.dpo_em_accuracy`, `dpo_em_correct`, `dpo_em_total` |
| **Module** | PracticeLab batch results, coder results, batch and coder PDFs, Excel exports, analytics |
| **Score impact** | None — chart scores unchanged. The coder PASS/FAIL **verdict** can change (rule below) |
| **Order** | After CR-016-Dec; backend first |
| **Decided by** | The user, 2026-12 |

## 1. Who passes

| | Before | After |
|---|---|---|
| Coder passes a batch | More than half their charts passed | Their **average score** is at or above the pass mark |
| Pass mark used | IP or OP mark only (E/M and ED Single Path were judged on OP's) | The specialty's own mark |
| Batch "pass rate" | Chart pass rate | Coders passed (each coder once) |

One function (`coder_verdict`) for every screen, PDF, workbook and analytics view.

## 2. Code accuracy (DPO)

- New per-batch switch **"Code accuracy (DPO) in reports"**, on by default. Off: no DPO in that batch's trainer screens, PDFs, Excel or analytics. It is always computed and stored, so switching it back on loses nothing.
- The existing coder switch (show DPO to coders) works only while the report switch is on.
- **E/M and ED Profee now compute DPO:** E/M code, Dx and Procedure, counted the DPO way.
- The "Grading Score" checkbox on batch creation was read by nothing and is removed; the score always runs.

## 3. Layout (numbers, little text)

- **Batch results and batch PDF:** tiles Charts coded · Average score · Passed · Failed · Code accuracy (DPO), with the DPO elements as small boxes beneath.
- **Coder PDF:** Charts · Average score · Code accuracy, PASS/FAIL on the average against the pass mark (the READY / AT RISK scale is gone).
- **Batch Excel:** Summary, **Coder Scores** (one row per coder: charts, average, result, DPO overall and per element), Results by Chart, Review.
- **Missed codes** in the batch PDF carry their descriptions (the "What it is" column was empty).
- **"Procedure"** names the procedure element everywhere (PCS or CPT alike).

## API

`PATCH /practicelab/batches/{id}/scoring` and `POST /practicelab/batches` take `dpo_reports`. Batch payloads gain `dpo_reports`, `dpo_supported`; results gain `dpo_em_accuracy` and `cumulative_dpo` per coder (plain dicts).

## Verified

`tests/test_reports_dpo.py` (10) plus updated pass-rule, export, specialty and visibility tests. Full suite passes at this commit.

## IT action

- **Same Python backend:** `git am code.patch`, deploy.
- **Rebuilt backend:** the pass rule, the columns, the switch and the report layouts above; then `frontend.patch`.
- **Tell trainers:** a coder's PASS/FAIL now follows their average score.
