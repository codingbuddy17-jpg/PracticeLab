# CR-016-Dec — E/M and ED Profee scoring rules

**Month: December 2026**

| | |
|---|---|
| **Commit** | `a712e04` |
| **Kind** | C (backend and frontend). No schema change |
| **Module** | PracticeLab E/M and ED Profee grading; Scoring Config → E/M |
| **Score impact** | **Yes** — E/M and ED Profee scores change. New charts at once; stored results when Re-score is applied |
| **Order** | After CR-015-Dec (needs CR-014-Dec's extra-code setting); backend first |
| **Decided by** | The user, 2026-12 |

| | Before | After |
|---|---|---|
| E/M level | Earned when the complexity word matched, so 99204 or 99284 for a 99214 key scored full marks | The **code** must match the key |
| Right code, wrong or missing modifier (E/M line or CPT line) | 0 for that part | Keeps **70%** of that part's points |
| Extra Dx or CPT | One key code's share of the part | The inpatient setting: 1 point each, at most 2 per part (one setting, on the IP-DRG tab) |
| Extra CPT when the key has none | Nothing | Costs points; 99292 on a critical-care key with no lines is not counted as extra |
| Same code twice on the key (e.g. 20610-RT and -LT) | Could pair the wrong side | Exact code + modifier pairs first |
| Parts below zero | Floored at 0 per part | A part may go below 0 on extras; the chart total never does |
| Config | Submit and re-grade read the config separately | One loader for both; E/M and ED Profee share one setting |

**Re-score existing E/M and ED Profee results** at the foot of Scoring Config → E/M: Preview, then Apply with the passphrase, as CR-014-Dec.

## API

New `POST /practicelab/config/scoring/rescore-em` (same body and report as `rescore-ip`).

## Verified

`tests/test_em_scoring_rules.py` (15, E/M and ED Profee), plus updated E/M grading and review tests. Full suite passes at this commit.

## IT action

- **Same Python backend:** `git am code.patch`, deploy, then Re-score on the E/M tab.
- **Rebuilt backend:** implement the rules above and the route; then `frontend.patch`.
- **Tell trainers:** stored E/M scores move when Re-score is applied.
