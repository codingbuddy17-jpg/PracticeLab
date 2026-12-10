# CR-021-Dec — One partial-credit rule; OP and ED Single Path on the IP rules

**Month: December 2026**

| | |
|---|---|
| **Commit** | `037e72b` |
| **Kind** | C (backend and frontend). No schema change |
| **Module** | PracticeLab grading (every specialty); Scoring Config → OP and ED Single Path; batch results Excel |
| **Score impact** | **Yes** — IP-DRG, OP family, ED Single Path, E/M and ED Profee. New charts at once; stored results when Re-score is applied |
| **Order** | After CR-020-Dec; backend first |
| **Decided by** | The user, 2026-12-10 |

## Partial credit (every specialty)

A right code with one wrong detail keeps **70%** of that code's points. Once per line: two wrong details on one line still keep 70%.

| Detail | Specialties | Before | After |
|---|---|---|---|
| POA (PDx and SDx) | IP-DRG | 0 | 70% |
| Modifier | OP family, ED Single Path | 0 | 70% |
| Modifier | E/M, ED Profee | 70% | 70% (unchanged) |
| Dx pointers | Surgery, E/M, ED Profee | 50% | 70% |
| Units | OP family, ED Single Path, E/M, ED Profee | 50% | 70% |

DPO is unchanged: POA still counts as its own defect.

## OP family (ED Facility, SDS, Surgery, Ancillary) and ED Single Path

| | Before | After |
|---|---|---|
| Section the key leaves out (no SDx, no CPT) | Free full weight; or the whole section lost if the coder added one | Weight shared across the sections that apply (the IP rule) |
| Extra code | Cancelled one matched code | The IP setting: 1 point each, at most 2 per section |
| Rounding | Banker's (82.5 → 82) | Half-up (82.5 → 83); sections add up to the total |
| ED Single Path level the key leaves blank | Scored 0, so a perfect chart reached 80 | Drops out; a perfect chart scores 100. A level coded there costs nothing |
| Ancillary CPT | Weight 0 | Not graded at all |

Measured on sample charts (ED Facility key: PDx S52.501A, CPT 25600-RT):

| Case | Before | After |
|---|---|---|
| Perfect | 100 | 100 |
| Extra SDx, key has none | 75 | 99 |
| Wrong modifier | 50 | 80 |
| 1-SDx key, right + 1 extra | 75 | 99 |
| Wrong units | 75 | 80 |
| ED Single Path, profee level blank in key, coded perfectly | 80 | 100 |
| IP, PDx POA wrong | 75 | 93 |
| IP, one of two SDx POA wrong | 88 | 96 |

## Screens and exports

- **Scoring Config → OP and ED Single Path:** the extra-code rule and the 70% rule stated; new **Re-score** panel (Preview free; Apply with the passphrase; closed batches only when ticked; logged on each batch changed).
- **Batch results Excel:** point headings use the batch specialty's own weights. ED Single Path shows PDx/SDx/ED levels/CPT plus Facility level and Professional level (Right / Wrong / Not in key). Ancillary shows PDx and SDx at 50 each.

## API

New `POST /practicelab/config/scoring/rescore-op` — same body and report as `rescore-ip`. Covers ED Facility, SDS, Surgery, Ancillary and ED Single Path.

## Verified

`tests/test_partial_credit_and_op_alignment.py` (29), plus updated scoring tests. Full suite passes at this commit.

## IT action

- **Same Python backend:** `git am code.patch`, deploy, then run **Re-score** on the IP-DRG, OP and E/M tabs (Preview, then Apply).
- **Rebuilt backend:** implement the rules above and the route; then `frontend.patch`.
- **Tell trainers:** stored scores move when Re-score is applied. Mostly up: extra codes and wrong details cost less.
