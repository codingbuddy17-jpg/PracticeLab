# CR-012-Dec — Specialty filter in Assessment analytics

**Month: December 2026**

| | |
|---|---|
| **Commit** | `1804ec0` |
| **Kind** | C (backend and frontend). No schema change |
| **Module** | Assessment analytics: Overview, Batches, Specialty, Topic, Questions, Matrix; batch PDF; TNI and matrix workbooks |
| **Score impact** | None. Display only. No figure changes unless a specialty is picked |
| **Order** | After CR-011-Dec (same files). Backend first |
| **Decided by** | The user, 2026-12: build now; with a specialty picked, hide pass rate and paper scores |

## Why

A paper mixes specialties, so topic-heavy pages carried every specialty's topics at once. Picking a specialty narrows each page to what a trainer is planning for.

## What changed

1. **A specialty picker beside the period and batch filters.**
   - Its options are the specialties that have answers.
   - On the Batches tab it appears alone, because that tab lists every batch whatever the period.
2. **It filters answers, not papers.**
   - Only sessions whose own paper carried the specialty are in the window.
   - Only its answers count toward any accuracy.
3. **Whole-paper figures are withheld.**
   - Pass rate, average score and a coder's paper score belong to the whole mixed paper.
   - With a specialty picked, the API returns them empty, and the screens, the batch PDF and the matrix export hide them.
   - The specialty's accuracy takes their place, coloured on the topic bands.
4. **Per tab:**

   | Tab | With a specialty picked |
   |---|---|
   | Overview | Specialty accuracy, assessments carrying it, coders, completion; accuracy by assessment chart |
   | Batches | Only batches whose papers carried it; the drill, TNI, coder × topic matrix, batch PDF and TNI workbook count only its answers; each coder's figure is their accuracy on it, first paper to latest |
   | Specialty | Unchanged list, the picked specialty highlighted |
   | Topic | Only its topics |
   | Questions | Only its questions; the tab's own specialty dropdown is removed in favour of the shared one |
   | Matrix | One column; Avg Score, Gap Count and Weakest Specialty hidden; sorts by its accuracy; the export has no Overall column |
5. **Labelled downloads.** A filtered PDF or workbook says the specialty in its title and file name, so it cannot pass for the whole batch.
6. **Not filtered, by design:**
   - Coder History and the single-paper Drill-down: a person's or a paper's own results.
   - The per-coder PDFs and the coder-reports ZIP. The ZIP button says so when a specialty is picked.

## Verified

- `tests/test_assessment_specialty_filter.py`, 8 tests:
  - Overview, Topic, Questions, Matrix and its export, the batch list, the drill and TNI, the batch PDF and the TNI workbook all follow the specialty;
  - By Specialty is never narrowed by it;
  - an unused specialty empties the window rather than being ignored.
- The guards were shown to fail with the filter removed.
- Full suite **2,986 passed**; contract and specialty checks pass; frontend builds; boot check 200.
- Every changed tab was checked on screen with no console errors.

## IT action

- **Same Python backend:** `git am code.patch` and deploy.
- **Rebuilt backend:**
  1. Add the `specialty` parameter and response fields in `openapi.diff.txt`.
  2. Then `git apply frontend.patch`. **Backend first:** the screens read the new fields.
- **Smoke:** `python3 scripts/smoke_deployed.py --base <your API>`, checks "CR-012-Dec overview honours specialty" and "CR-012-Dec batch list honours specialty". No data needed.
