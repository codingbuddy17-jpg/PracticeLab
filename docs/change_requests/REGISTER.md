# Change request register

Changes made in the original application after the migration, for the IT team
to carry into their deployment. **Every CR works for either kind of
deployment:**

| If your deployment… | For each CR, in number order |
|---|---|
| **runs this same Python backend** | `git am docs/change_requests/CR-NNN/code.patch`, run the checks, deploy. `code.patch` is the complete committed change (backend, frontend, scripts, tests); schema columns are added automatically on startup. Applied in order to the pre-CR-001 code, all patches reproduce the original app exactly. |
| **rebuilt the backend** (e.g. .NET) and kept this React frontend | implement the rules in `CR-NNN.md`, run any DDL it lists, then `git apply frontend.patch`. For a Kind C change, the backend comes first: the shared frontend calls the new behaviour. |

Each CR folder holds `CR-NNN.md` (what changed, why, the exact rules, acceptance
tests, and a section for the same-backend route), `code.patch`,
`frontend.patch`, and `openapi.diff.txt`. Verify a deployment with
`python3 scripts/smoke_deployed.py --base <your API> [--session <id>]`.

`docs/PracticeLab_Change_Register.xlsx` is the detailed index: one row per CR
(with the same-backend action and IT's status columns), one row per file-level
change, and a backlog of what is proposed but not built.

Kinds: **A** frontend only · **B** backend only · **C** both · **D** schema · **Docs** documentation.

<!-- register:start -->
| CR | Month | Title | Kind | Score impact | Schema | Commits | Apply order |
|---|---|---|---|---|---|---|---|
| [001](CR-001/CR-001.md) | Nov 2026 | Practice review shows right as well as wrong; E/M review classified; Excel export | C | No | None | `db51300, f6198ef` | Backend first, then frontend patch |
| [002](CR-002/CR-002.md) | Nov 2026 | E/M primary diagnosis becomes a scoring factor; diagnosis dots ignored | B | Yes | None | `bccf4ff` | After CR-001 |
| [003](CR-003/CR-003.md) | Nov 2026 | Code descriptions on review, DRG, key-check, auditor-review and analytics screens | C | No | None | `08e8b3a` | After CR-001; backend first, then frontend patch |
| [004](CR-004/CR-004.md) | Nov 2026 | Chart viewer reads charts as documents and sections, like an EHR | A | No | None | `3846e06` | Any time: frontend patch only |
| [005](CR-005/CR-005.md) | Nov 2026 | CMS POA exempt list applied everywhere POA is keyed, coded, audited or graded | C+D | Yes | code_descriptions.poa_exempt BOOLEAN | `6e32710, 2847e8b` | DDL, backend rules, run loader, then frontend patch |
| [006](CR-006/CR-006.md) | Nov 2026 | Report button on each Auditor batch row | A | No | None | `9c443bc` | Any time: frontend patch only |
| [007](CR-007/CR-007.md) | Nov 2026 | A same-family code is a wrong code, not a miss | C | No | None | `78256e8` | Backend first, then frontend patch |
| [008](CR-008/CR-008.md) | Nov 2026 | Runbook and container guide updated for the POA exempt list (documentation) | Docs | No | None | `30daf10` | Read with CR-005 |
| [009](CR-009/CR-009.md) | Nov 2026 | Coding aids: seven quiet cue categories behind one menu | A | No | None | `cd9a0c9` | Any time after CR-004: frontend patch only |
| [010-Nov](CR-010-Nov/CR-010-Nov.md) | Nov 2026 | E/M review shows the diagnoses behind its Dx score | B | No | None | `cb8667b` | After CR-001 and CR-002 |
| [011-Nov](CR-011-Nov/CR-011-Nov.md) | Nov 2026 | One review standard for every specialty | C | No | None | `d88e158` | After CR-010-Nov; backend first, then frontend patch |
| [012-Nov](CR-012-Nov/CR-012-Nov.md) | Nov 2026 | Code lists stored per specialty; PDx POA and exempt rule in the review | C | No | None | `38d8a64` | After CR-011-Nov; backend first, then frontend patch |
| [001-Dec](CR-001-Dec/CR-001-Dec.md) | Dec 2026 | Stop every deploy switching DPO off on IP-DRG and ED batches | B | No | None | `f80ad5c` | First, on its own |
| [002-Dec](CR-002-Dec/CR-002-Dec.md) | Dec 2026 | Accuracy (DPO) counts every code's POA, the same in both modules | B | Yes | None | `6a1954f` | After CR-001-Dec |
| [003-Dec](CR-003-Dec/CR-003-Dec.md) | Dec 2026 | Coder and auditor parity; exports, reports and analytics standardised | C+D | No | audit_chart_drafts.flagged, audit_batches.use_dpo BOOLEAN | `64dc6f8` | After CR-002-Dec; backend first, then frontend patch |
| [004-Dec](CR-004-Dec/CR-004-Dec.md) | Dec 2026 | Trainers always see Accuracy (DPO); the batch switch governs only the coder | C | No | None | `aca3f54` | After CR-003-Dec; backend first |
| [005-Dec](CR-005-Dec/CR-005-Dec.md) | Dec 2026 | Assessment question results, and correcting a question's key for the whole assessment | C | Yes | assessment_responses.voided | `40920df` | After CR-004-Dec; backend first |
| [006-Dec](CR-006-Dec/CR-006-Dec.md) | Dec 2026 | Auditor Matrix tab bounded for large batches | A | No | None | `73fa587` | Any time |
| [007-Dec](CR-007-Dec/CR-007-Dec.md) | Dec 2026 | Access management in all three modules | C | No | session_events (new table); assessment_sessions.active_device, last_seen_at | `66b11cd` | After CR-005-Dec; backend first |
| [008-Dec](CR-008-Dec/CR-008-Dec.md) | Dec 2026 | Join link with Employee ID and PIN | C | No | join_windows (new table) | `f35d8eb` | After CR-007-Dec; backend first; route /join/* to index.html |
| [009-Dec](CR-009-Dec/CR-009-Dec.md) | Dec 2026 | Assessment batch TNI revamp, and the batch TNI workbook | C | No | None | `ae97e6b` | After CR-005-Dec; backend first |
| [010-Dec](CR-010-Dec/CR-010-Dec.md) | Dec 2026 | Access codes for large batches, and the auditor code clash | A | No | None | `22eb139` | Independent; backend only |
| [011-Dec](CR-011-Dec/CR-011-Dec.md) | Dec 2026 | Batch TNI bands every topic, tagging limited data | C | No | None | `273ece2` | After CR-009-Dec; backend first |
| [012-Dec](CR-012-Dec/CR-012-Dec.md) | Dec 2026 | Specialty filter in Assessment analytics | C | No | None | `1804ec0` | After CR-011-Dec; backend first |
| [013-Dec](CR-013-Dec/CR-013-Dec.md) | Dec 2026 | Delete Sessions guarded, and E/M key edits re-grade | C | Yes | None | `3ea493d` | After CR-012-Dec; backend first |
| [014-Dec](CR-014-Dec/CR-014-Dec.md) | Dec 2026 | IP-DRG scoring: one 100-point scale, extra codes, DRG pending | C | Yes | scoring_configs.extra_code_points, extra_code_cap | `9ee6b5d` | After CR-013-Dec; backend first; then Re-score (IP) |
| [015-Dec](CR-015-Dec/CR-015-Dec.md) | Dec 2026 | Submitted codes stop opening after 3 days | B | No | None | `9639c43` | After CR-014-Dec |
| [016-Dec](CR-016-Dec/CR-016-Dec.md) | Dec 2026 | E/M and ED Profee scoring rules | C | Yes | None | `a712e04` | After CR-015-Dec; backend first; then Re-score (E/M) |
| [017-Dec](CR-017-Dec/CR-017-Dec.md) | Dec 2026 | Reports: average-score pass rule, DPO switch, one layout | C | Verdict only | batches.dpo_reports; grading_results.dpo_em_accuracy, dpo_em_correct, dpo_em_total | `f704e9b` | After CR-016-Dec; backend first |
| [018-Dec](CR-018-Dec/CR-018-Dec.md) | Dec 2026 | Auditor reports aligned with PracticeLab | C | No | None | `de8af57` | After CR-017-Dec; backend first |
| [019-Dec](CR-019-Dec/CR-019-Dec.md) | Dec 2026 | E/M and ED Profee errors in every error table | B | No | None | `070dd5f` | After CR-018-Dec; then Re-score (E/M) fills old results |
| [020-Dec](CR-020-Dec/CR-020-Dec.md) | Dec 2026 | Reactivate an expired assessment code | C | No | None | `5a828f7` | After CR-019-Dec; backend first |
| [021-Dec](CR-021-Dec/CR-021-Dec.md) | Dec 2026 | One partial-credit rule; OP and ED Single Path on the IP rules | C | Yes | None | `037e72b` | After CR-020-Dec; backend first; then Re-score (IP, OP, E/M) |
| [022-Dec](CR-022-Dec/CR-022-Dec.md) | Dec 2026 | E/M totals stored and judged as the same whole number | B | Yes | None | `5407d58` | After CR-021-Dec; then Re-score (E/M) once |
| [023-Dec](CR-023-Dec/CR-023-Dec.md) | Dec 2026 | Release assessment results after the sitting | C | No | 2 columns (generated_assessments) | `f90975e` | After CR-022-Dec; backend first |
| [024-Dec](CR-024-Dec/CR-024-Dec.md) | Dec 2026 | Release PracticeLab and Auditor results after the batch | C | No | 4 columns (batches, audit_batches) | `cf164fe` | After CR-023-Dec; backend first |
| [025-Dec](CR-025-Dec/CR-025-Dec.md) | Dec 2026 | No results workbook for coders or auditors | C | No | None | `82d5d6b` | After CR-024-Dec |

Built 17 December 2026 by `docs/_change_register_build.py`, which also writes `docs/PracticeLab_Change_Register.xlsx` — the detailed version, with one row per file-level change and the columns IT uses to track progress.

**Backlog: proposed, not built**

| Item | Title | Status |
|---|---|---|
| B-001 | Auditor results review after submission | Logged at the user's request; design to be proposed before building. |
| B-002 | Text for scanned / image-only charts (OCR) | Deferred: the user reports scanned charts are rare. |
<!-- register:end -->
