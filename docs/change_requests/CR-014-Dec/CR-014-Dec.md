# CR-014-Dec — IP-DRG scoring: one 100-point scale, extra codes, DRG pending

**Month: December 2026**

| | |
|---|---|
| **Commit** | `9ee6b5d` |
| **Kind** | C (backend and frontend) |
| **Schema** | Two new columns, added at startup: `scoring_configs.extra_code_points`, `scoring_configs.extra_code_cap` (FLOAT, NULL = defaults 1 and 2) |
| **Module** | PracticeLab, IP-DRG: grading, Scoring Config, DRG Review, batch results, coder results |
| **Score impact** | **Yes** — IP-DRG scores change. New charts at once; stored results only when a trainer applies Re-score |
| **Order** | After CR-013-Dec; backend first, then `frontend.patch` |
| **Decided by** | The user, 2026-12 |

## 1. How an inpatient chart is scored

| | Before | After |
|---|---|---|
| Scale | Stored score left DRG out and stretched PDx + SDx + PCS to 100; a DRG-reviewed chart stored codes + DRG — two scales side by side | One scale: PDx + SDx + PCS + DRG = 100 on every chart |
| Section the key does not use (no SDx, or no PCS) | Full weight given away free | Its weight is spread over the sections that apply, DRG included |
| Extra code | Cost one key code's share of the section (one extra on a one-code section wiped it) | Costs **1 point** each, at most **2 per section** (both settable; 0 = no deduction) |
| Extra code in a section the key does not use | Section scored 0 | 1 point each, same cap |
| PDx right, POA wrong | Flagged the DRG | Does not flag the DRG (a POA difference does not move the DRG); still loses the PDx points |
| Rounding | Banker's rounding (82.5 → 82) | Half up (82.5 → 83); the section points shown add up to the total |

## 2. DRG: scored automatically or pending

| Chart | Score |
|---|---|
| Not flagged by the DRG triggers | DRG earns its points automatically |
| Flagged, no trainer decision | **Pending**: no total and no pass/fail; left out of averages and pass rates; the coder sees "Score pending: your trainer is reviewing the DRG" |
| Flagged, decided | DRG correct → its points; DRG wrong → 0 |

- The question on both review screens (DRG Review tab, batch results) is now "Is the coder's DRG correct?" and shows what the DRG is worth on that chart.
- A decision can be changed; it is re-scored from the sections each time, so a repeat never compounds. Each decision is logged in the batch's access activity ("DRG decision").
- Re-grading a chart (key edit, re-score) keeps the trainer's decision. Before, re-grading after a key edit crashed on a reviewed chart.

## 3. Settings and Re-score

- **Scoring Config → IP-DRG → Extra Codes:** points per extra code and cap per section.
- **Re-score existing inpatient results** (foot of the IP-DRG tab): **Preview** shows per batch how many results change and the average before → after, and writes nothing. **Apply** needs the passphrase, writes the new scores and logs "Re-scored" on each batch it changed. Closed batches only when ticked.

## API

`openapi.diff.txt`. New `POST /practicelab/config/scoring/rescore-ip`; `PUT /practicelab/config/scoring` takes `extra_code_points` and `extra_code_cap` for IP. Results gain `drg_pending`, `drg_score`, `drg_weight`, `drg_reviewed_by` (plain dicts, not in the OpenAPI diff).

## Verified

- `tests/test_ip_drg_scoring.py` (21): redistribution, extra-code points and cap, settings, POA-only PDx, pending, decisions on both screens agree and do not compound, decision logged, key edit keeps the decision, re-score preview writes nothing and spares closed batches.
- Existing engine and scoring tests updated to the one-scale model. Full suite passes at this commit.

## IT action

- **Same Python backend:** `git am code.patch`, deploy. Then Scoring Config → IP-DRG → Re-score: Preview, then Apply.
- **Rebuilt backend:** implement the scoring rules above, the two columns, the re-score route; then `frontend.patch`.
- **Tell trainers:** stored IP-DRG scores move when Re-score is applied; flagged charts wait for a DRG decision.
- **Smoke:** `smoke_deployed.py` checks the extra-code setting, the preview, and that Apply without the passphrase is refused.
