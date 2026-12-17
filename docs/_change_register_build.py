"""
Builds docs/PracticeLab_Change_Register.xlsx AND the table in
docs/change_requests/REGISTER.md, from the one list below.

The change register records every change made to the original application
since the migration, for the IT team carrying them into their deployment
(this React frontend kept, the PostgreSQL dump restored, the backend rebuilt
in .NET). The CR markdown files hold the full spec; this workbook is the
detailed, filterable index: one row per CR on the Register sheet, one row per
file-level change on Change Detail, so "everything that changes scoring" or
"everything IT must build in .NET" is one filter.

One source for both outputs, because two hand-kept copies of one list drift —
see _chart_taxonomy_data.py for the time that cost this project. Add a change
HERE and rebuild; never edit the workbook or the REGISTER.md table by hand.

    python3 docs/_change_register_build.py

IT's progress columns (status, owner, notes) are theirs to fill in the
workbook. They are not in REGISTER.md on purpose: the markdown would go stale
the moment IT updated the workbook.
"""
import datetime as _dt
import os
import re

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "PracticeLab_Change_Register.xlsx")
REGISTER_MD = os.path.join(HERE, "change_requests", "REGISTER.md")
BUILT = _dt.date.today().strftime("%d %B %Y")

# ── The register ──────────────────────────────────────────────────────────────

CRS = [
    {
        "id": "CR-001",
        "title": "Practice review shows right as well as wrong; E/M review classified; Excel export",
        "kind": "C", "module": "PracticeLab — post-submit review",
        "score_impact": "No", "schema": "None",
        "commits": "db51300, f6198ef", "date": "2026-11-19",
        "order": "Backend first, then frontend patch",
        "spec": "change_requests/CR-001/CR-001.md",
        "summary": ("Every graded chart carries a classified side-by-side of key and coder "
                    "(right and wrong). E/M and ED Profee are sectioned: E/M level, diagnoses, "
                    "CPT, then COPA / Data Review / Risk element by element. Trainer and coder "
                    "screens render it; an Excel export downloads it."),
    },
    {
        "id": "CR-002",
        "title": "E/M primary diagnosis becomes a scoring factor; diagnosis dots ignored",
        "kind": "B", "module": "PracticeLab — E/M and ED Profee grading",
        "score_impact": "Yes", "schema": "None",
        "commits": "bccf4ff", "date": "2026-11-19",
        "order": "After CR-001",
        "spec": "change_requests/CR-002/CR-002.md",
        "summary": ("Primary diagnosis earns half the Dx weight, all or nothing, only when listed "
                    "first; secondaries share the other half. E119 now matches E11.9. Stored "
                    "scores are not rescored; Re-grade applies the rule."),
    },
    {
        "id": "CR-003",
        "title": "Code descriptions on review, DRG, key-check, auditor-review and analytics screens",
        "kind": "C", "module": "PracticeLab + Auditor trainer screens, analytics",
        "score_impact": "No", "schema": "None",
        "commits": "08e8b3a", "date": "2026-11-19",
        "order": "After CR-001; backend first, then frontend patch",
        "spec": "change_requests/CR-003/CR-003.md",
        "summary": ("Descriptions where codes are READ and judged, not only where typed: the review "
                    "and its export, DRG Review, CC/MCC key check, the trainer's auditor review, "
                    "and hover tooltips on most-missed codes. Wrap or truncate inside their column; "
                    "no overflow."),
    },
]

CRS.append({
    "id": "CR-004",
    "title": "Chart viewer reads charts as documents and sections, like an EHR",
    "kind": "A", "module": "Chart Library viewer (the chart screen coders and auditors work from)",
    "score_impact": "No", "schema": "None",
    "commits": "3846e06", "date": "2026-11-19",
    "order": "Any time: frontend patch only",
    "spec": "change_requests/CR-004/CR-004.md",
    "summary": ("Section detection went from 3 of 17 to 15 of 15 on a sample H&P. Navigator of "
                "documents and sections that follows the reader, jump to the exact heading, side-by-side "
                "scan view, optional coding-aid highlighting, keyboard section stepping, reopens where "
                "the reader left off."),
})

CRS.append({
    "id": "CR-005",
    "title": "CMS POA exempt list applied everywhere POA is keyed, coded, audited or graded",
    "kind": "C+D", "module": "Code sets · PracticeLab · Auditor",
    "score_impact": "Yes", "schema": "code_descriptions.poa_exempt BOOLEAN",
    "commits": "6e32710, 2847e8b", "date": "2026-11-19",
    "order": "DDL, backend rules, run loader, then frontend patch",
    "spec": "change_requests/CR-005/CR-005.md",
    "summary": ("Loads the CMS FY POA exempt list (38,399 codes FY2027). Exempt codes get POA E "
                "automatically and greyed on coder, key editor and auditor screens; keys store E on "
                "upload/edit and existing keys are corrected once; POA on exempt codes is not graded; "
                "the auditor generator never plants POA errors on them."),
})

CRS.append({
    "id": "CR-006", "title": "Report button on each Auditor batch row",
    "kind": "A", "module": "Auditor — Audit Batches list", "score_impact": "No", "schema": "None",
    "commits": "9c443bc", "date": "2026-11-19", "order": "Any time: frontend patch only",
    "spec": "change_requests/CR-006/CR-006.md",
    "summary": "The audit batch list gets PracticeLab's per-row Report (PDF) button, disabled with a reason when nothing is scored.",
})
CRS.append({
    "id": "CR-007", "title": "A same-family code is a wrong code, not a miss",
    "kind": "C", "module": "PracticeLab grading feedback, review screen/export, analytics", "score_impact": "No",
    "schema": "None", "commits": "78256e8", "date": "2026-11-19", "order": "Backend first, then frontend patch",
    "spec": "change_requests/CR-007/CR-007.md",
    "summary": ("Z77.9 entered for Z77.8 is reported as Wrong code with both codes, not 'Missed Z77.8'. Pairs "
                "unmatched codes in the same ICD-10-CM category, PCS root operation or CPT first four. Display only."),
})

CRS.append({
    "id": "CR-008", "title": "Runbook and container guide updated for the POA exempt list (documentation)",
    "kind": "Docs", "module": "IT handover documents", "score_impact": "No", "schema": "None",
    "commits": "30daf10", "date": "2026-11-19", "order": "Read with CR-005",
    "spec": "change_requests/CR-008/CR-008.md",
    "summary": ("No application change. DATABASE_MIGRATION_RUNBOOK.md §8 and the container guide (markdown and "
                "Word) now cover the POA exempt list: the column it needs first, the one-time key correction, "
                "the offline file, the status fields, and the October re-run."),
})

CRS.append({
    "id": "CR-009", "title": "Coding aids: seven quiet cue categories behind one menu",
    "kind": "A", "module": "Chart viewer — Text / Side-by-side", "score_impact": "No", "schema": "None",
    "commits": "cd9a0c9", "date": "2026-11-19", "order": "Any time after CR-004: frontend patch only",
    "spec": "change_requests/CR-009/CR-009.md",
    "summary": ("Coding aids grow from two highlight colours to seven categories (uncertain, negated/history, "
                "linkage, query, specificity, site, POA timing) as thin underlines, behind one menu with counts, "
                "per-category switches and next/previous; setting-aware tooltips; final-diagnosis emphasis."),
})

CRS.append({
    "id": "CR-010-Nov", "title": "E/M review shows the diagnoses behind its Dx score",
    "kind": "B", "module": "PracticeLab E/M & ED Profee review; E/M re-grade", "score_impact": "No",
    "schema": "None", "commits": "cb8667b", "date": "2026-11-19", "order": "After CR-001 and CR-002",
    "spec": "change_requests/CR-010-Nov/CR-010-Nov.md",
    "summary": ("E/M results stored without code lists (submitted before Aug 2026, or re-graded) showed a Dx "
                "score over an empty section. The review falls back to the E/M key and the coder's form; "
                "re-grade now stores the lists. Found live on EM007."),
})

CRS.append({
    "id": "CR-011-Nov", "title": "One review standard for every specialty",
    "kind": "C", "module": "Practice review (trainer, coder, export); batch Results; Auditor review", "score_impact": "No",
    "schema": "None", "commits": "d88e158", "date": "2026-11-19", "order": "After CR-010-Nov; backend first, then frontend patch",
    "spec": "change_requests/CR-011-Nov/CR-011-Nov.md",
    "summary": ("Scoring notes removed (they repeated the review rows); the four facts only they held -- PDx POA, "
                "CPT pointers, ED level, CC/MCC weight -- moved onto rows. Correct rows fold behind a click; one "
                "header and one colour set on every review screen."),
})

CRS.append({
    "id": "CR-012-Nov", "title": "Code lists stored per specialty; PDx POA and exempt rule in the review",
    "kind": "C", "module": "Practice submit/re-grade; review; auditor observed plantings; Specificity Drops",
    "score_impact": "No", "schema": "None", "commits": "38d8a64", "date": "2026-11-19",
    "order": "After CR-011-Nov; backend first, then frontend patch",
    "spec": "change_requests/CR-012-Nov/CR-012-Nov.md",
    "summary": ("A blank E/M form sent with every chart made IP/OP/ED Single Path results store empty SDx and CPT "
                "lists (since late Aug 2026): review sections vanished and observed plantings invented misses. "
                "E/M now decided by specialty; empty lists repaired on read; PDx POA shown; exempt codes marked."),
})

CRS.append({
    "id": "CR-001-Dec", "title": "Stop every deploy switching DPO off on IP-DRG and ED batches",
    "kind": "B", "module": "PracticeLab batch scoring (Accuracy (DPO))", "score_impact": "No",
    "schema": "None", "commits": "f80ad5c", "date": "2026-12-01", "order": "First, on its own",
    "spec": "change_requests/CR-001-Dec/CR-001-Dec.md",
    "summary": ("A boot-time clean-up compared enum values with the enum names the column stores, so every "
                "deploy switched DPO off on IP-DRG, ED Facility and ED Single Path batches. Both spellings now."),
})

CRS.append({
    "id": "CR-002-Dec", "title": "Accuracy (DPO) counts every code's POA, the same in both modules",
    "kind": "B", "module": "Coder and auditor Accuracy (DPO)", "score_impact": "Yes",
    "schema": "None", "commits": "6a1954f", "date": "2026-12-01", "order": "After CR-001-Dec",
    "spec": "change_requests/CR-002-Dec/CR-002-Dec.md",
    "summary": ("Exempt POA codes count as correct opportunities (coder); auditor DPO overall = code lines + POA, "
                "a POA error is a POA defect. New and re-graded work only."),
})

CRS.append({
    "id": "CR-003-Dec", "title": "Coder and auditor parity; exports, reports and analytics standardised",
    "kind": "C+D", "module": "Sessions, results, trainer review, all exports and PDFs, auditor analytics",
    "score_impact": "No", "schema": "audit_chart_drafts.flagged, audit_batches.use_dpo BOOLEAN",
    "commits": "64dc6f8", "date": "2026-12-01", "order": "After CR-002-Dec; backend first, then frontend patch",
    "spec": "change_requests/CR-003-Dec/CR-003-Dec.md",
    "summary": ("Shared session screens, auditor flag/autosave; results and DPO gated per batch; auditor review in the "
                "coder's format with descriptions and notes; one Excel layout; new auditor exports; PDF depth and "
                "closing summaries; auditor Topics/Matrix."),
})

CRS.append({
    "id": "CR-004-Dec", "title": "Trainers always see Accuracy (DPO); the batch switch governs only the coder",
    "kind": "C", "module": "PracticeLab batch results, trainer review, analytics, coder PDF", "score_impact": "No",
    "schema": "None", "commits": "aca3f54", "date": "2026-12-01", "order": "After CR-003-Dec; backend first",
    "spec": "change_requests/CR-004-Dec/CR-004-Dec.md",
    "summary": ("The batch DPO switch hid DPO from trainers as well as coders. Trainer views, analytics and reports "
                "now always show it; coders see theirs only when the batch allows."),
})

CRS.append({
    "id": "CR-005-Dec", "title": "Assessment question results, and correcting a question's key for the whole assessment",
    "kind": "C", "module": "Assessment drill-down, session review, responses export", "score_impact": "Yes",
    "schema": "assessment_responses.voided", "commits": "40920df", "date": "2026-12-08", "order": "After CR-004-Dec; backend first",
    "spec": "change_requests/CR-005-Dec/CR-005-Dec.md",
    "summary": ("Who answered each question right or wrong; re-key (by option text) or void a question across every "
                "paper of an assessment, re-grading what was submitted. Scores move only when a trainer does it."),
})

CRS.append({
    "id": "CR-006-Dec", "title": "Auditor Matrix tab bounded for large batches",
    "kind": "A", "module": "Auditor analytics, Matrix tab", "score_impact": "No",
    "schema": "None", "commits": "73fa587", "date": "2026-12-08", "order": "Any time",
    "spec": "change_requests/CR-006-Dec/CR-006-Dec.md",
    "summary": "Search past a dozen auditors and a page at a time, so the tab no longer grows with the batch.",
})

CRS.append({
    "id": "CR-007-Dec", "title": "Access management in all three modules",
    "kind": "C", "module": "PracticeLab, Auditor and Assessment batches; session screens", "score_impact": "No",
    "schema": "session_events (new table); assessment_sessions.active_device, last_seen_at",
    "commits": "66b11cd", "date": "2026-12-08", "order": "After CR-005-Dec; backend first",
    "spec": "change_requests/CR-007-Dec/CR-007-Dec.md",
    "summary": ("Release a browser, reissue a code and add someone late, in all three modules, every action logged; "
                "the assessment one-device lock; the claim now covers save and submit."),
})

CRS.append({
    "id": "CR-008-Dec", "title": "Join link with Employee ID and PIN",
    "kind": "C", "module": "PracticeLab, Auditor and Assessment batches; public page /join/{link}", "score_impact": "No",
    "schema": "join_windows (new table)", "commits": "f35d8eb", "date": "2026-12-08",
    "order": "After CR-007-Dec; backend first; route /join/* to index.html",
    "spec": "change_requests/CR-008-Dec/CR-008-Dec.md",
    "summary": ("A link and a PIN said in the room show a person their own existing access code. Looks up only; "
                "never creates or changes a code."),
})

CRS.append({
    "id": "CR-009-Dec", "title": "Assessment batch TNI revamp, and the batch TNI workbook",
    "kind": "C", "module": "Assessment analytics, batch PDF, coder PDF", "score_impact": "No",
    "schema": "None", "commits": "ae97e6b", "date": "2026-12-08", "order": "After CR-005-Dec; backend first",
    "spec": "change_requests/CR-009-Dec/CR-009-Dec.md",
    "summary": ("TNI built once server-side: RAG 85/75, minimum evidence, merged topic spellings, why and what to do, "
                "progress across papers, trainer-only coder actions, and a six-sheet workbook."),
})

CRS.append({
    "id": "CR-010-Dec", "title": "Access codes for large batches, and the auditor code clash",
    "kind": "A", "module": "PracticeLab, Auditor and Assessment code generation", "score_impact": "No",
    "schema": "None", "commits": "22eb139", "date": "2026-12-08", "order": "Independent; backend only",
    "spec": "change_requests/CR-010-Dec/CR-010-Dec.md",
    "summary": ("Auditor allocation could fail on a duplicate code; all four code-issuing routes now check codes "
                "in bulk and write multi-row INSERTs, a fixed cost whatever the batch size."),
})

CRS.append({
    "id": "CR-011-Dec", "title": "Batch TNI bands every topic, tagging limited data",
    "kind": "C", "module": "Assessment batch TNI: screen, batch PDF, TNI workbook", "score_impact": "No",
    "schema": "None", "commits": "273ece2", "date": "2026-12-08", "order": "After CR-009-Dec; backend first",
    "spec": "change_requests/CR-011-Dec/CR-011-Dec.md",
    "summary": ("Every answered topic is banded; one under 5 answers or 2 questions is tagged 'Limited data' and "
                "its action is 'Re-check on the next paper'. The 'Not enough evidence' bucket is gone."),
})

CRS.append({
    "id": "CR-012-Dec", "title": "Specialty filter in Assessment analytics",
    "kind": "C", "module": "Assessment analytics tabs, batch PDF, TNI and matrix workbooks", "score_impact": "No",
    "schema": "None", "commits": "1804ec0", "date": "2026-12-08", "order": "After CR-011-Dec; backend first",
    "spec": "change_requests/CR-012-Dec/CR-012-Dec.md",
    "summary": ("A specialty picker that filters answers, not papers; pass rate and paper scores are withheld while "
                "one is picked and that specialty's accuracy shown instead."),
})

CRS.append({
    "id": "CR-013-Dec", "title": "Delete Sessions guarded, and E/M key edits re-grade",
    "kind": "C", "module": "Assessment Sessions screen; PracticeLab E/M answer keys", "score_impact": "Yes",
    "schema": "None", "commits": "3ea493d", "date": "2026-12-08", "order": "After CR-012-Dec; backend first",
    "spec": "change_requests/CR-013-Dec/CR-013-Dec.md",
    "summary": ("Deleting sessions needs the passphrase, is refused once anyone has started and is logged. "
                "Changing an existing E/M key needs the passphrase and re-grades results already scored on it."),
})

CRS.append({
    "id": "CR-014-Dec", "title": "IP-DRG scoring: one 100-point scale, extra codes, DRG pending",
    "kind": "C", "module": "PracticeLab IP-DRG grading, Scoring Config, DRG Review", "score_impact": "Yes",
    "schema": "scoring_configs.extra_code_points, extra_code_cap", "commits": "9ee6b5d", "date": "2026-12-10",
    "order": "After CR-013-Dec; backend first; then Re-score (IP)",
    "spec": "change_requests/CR-014-Dec/CR-014-Dec.md",
    "summary": ("Unused sections spread their weight; extra codes cost 1 point each, max 2 per section; "
                "flagged charts pend until the DRG is decided; Re-score with Preview/Apply."),
})

CRS.append({
    "id": "CR-015-Dec", "title": "Submitted codes stop opening after 3 days",
    "kind": "B", "module": "PracticeLab and Auditor access codes", "score_impact": "No",
    "schema": "None", "commits": "9639c43", "date": "2026-12-10", "order": "After CR-014-Dec",
    "spec": "change_requests/CR-015-Dec/CR-015-Dec.md",
    "summary": "A submitted code opens for 3 days after that person's submission, then answers 410.",
})

CRS.append({
    "id": "CR-016-Dec", "title": "E/M and ED Profee scoring rules",
    "kind": "C", "module": "PracticeLab E/M and ED Profee grading", "score_impact": "Yes",
    "schema": "None", "commits": "a712e04", "date": "2026-12-10",
    "order": "After CR-015-Dec; backend first; then Re-score (E/M)",
    "spec": "change_requests/CR-016-Dec/CR-016-Dec.md",
    "summary": ("Exact code match; a wrong modifier keeps 70%; extra codes on the inpatient setting; "
                "one config for submit and re-grade; Re-score for E/M."),
})

CRS.append({
    "id": "CR-017-Dec", "title": "Reports: average-score pass rule, DPO switch, one layout",
    "kind": "C", "module": "PracticeLab results, PDFs, Excel, analytics", "score_impact": "Verdict only",
    "schema": "batches.dpo_reports; grading_results.dpo_em_accuracy, dpo_em_correct, dpo_em_total",
    "commits": "f704e9b", "date": "2026-12-10", "order": "After CR-016-Dec; backend first",
    "spec": "change_requests/CR-017-Dec/CR-017-Dec.md",
    "summary": ("A coder passes on their average score; per-batch DPO report switch (on by default); "
                "DPO for E/M and ED Profee; tiles and a Coder Scores tab; 'Procedure' everywhere."),
})

CRS.append({
    "id": "CR-018-Dec", "title": "Auditor reports aligned with PracticeLab",
    "kind": "C", "module": "Auditor analytics, PDFs, Excel", "score_impact": "No",
    "schema": "None", "commits": "de8af57", "date": "2026-12-10", "order": "After CR-017-Dec; backend first",
    "spec": "change_requests/CR-018-Dec/CR-018-Dec.md",
    "summary": ("Pass rate counts each auditor once; PASS/FAIL verdict; coder-style PDFs; Auditor Scores tab; "
                "E/M code its own DPO element; 'Procedure' labels."),
})

CRS.append({
    "id": "CR-019-Dec", "title": "E/M and ED Profee errors in every error table",
    "kind": "B", "module": "PracticeLab E/M and ED Profee reports", "score_impact": "No",
    "schema": "None", "commits": "070dd5f", "date": "2026-12-10",
    "order": "After CR-018-Dec; then Re-score (E/M) fills old results",
    "spec": "change_requests/CR-019-Dec/CR-019-Dec.md",
    "summary": "E/M code errors are written to grading_feedback as IP and OP write theirs.",
})

CRS.append({
    "id": "CR-020-Dec", "title": "Reactivate an expired assessment code",
    "kind": "C", "module": "Assessment Sessions screen", "score_impact": "No",
    "schema": "None", "commits": "5a828f7", "date": "2026-12-10", "order": "After CR-019-Dec; backend first",
    "spec": "change_requests/CR-020-Dec/CR-020-Dec.md",
    "summary": ("Same ID and paper reopen for 8 hours from the click, never-started papers only, logged. "
                "An expired code now answers 410 instead of a server error."),
})

CRS.append({
    "id": "CR-021-Dec", "title": "One partial-credit rule; OP and ED Single Path on the IP rules",
    "kind": "C", "module": "PracticeLab grading (all specialties), Scoring Config, batch Excel",
    "score_impact": "Yes", "schema": "None", "commits": "037e72b", "date": "2026-12-10",
    "order": "After CR-020-Dec; backend first; then Re-score (IP, OP, E/M)",
    "spec": "change_requests/CR-021-Dec/CR-021-Dec.md",
    "summary": ("A right code with a wrong POA, modifier, pointers or units keeps 70%, once per line. "
                "OP family and ED Single Path: unused sections redistributed, extras on the inpatient "
                "setting, half-up rounding, a blank ED level drops out. Excel weights per specialty; "
                "Re-score for OP and ED Single Path."),
})

CRS.append({
    "id": "CR-022-Dec", "title": "E/M totals stored and judged as the same whole number",
    "kind": "B", "module": "PracticeLab grading: E/M and ED Profee", "score_impact": "Yes",
    "schema": "None", "commits": "5407d58", "date": "2026-12-17",
    "order": "After CR-021-Dec; then Re-score (E/M) once",
    "spec": "change_requests/CR-022-Dec/CR-022-Dec.md",
    "summary": ("An E/M total is rounded half-up to a whole number before it is stored and before PASS/FAIL, "
                "so the stored score and the verdict agree and Re-score settles."),
})

CRS.append({
    "id": "CR-023-Dec", "title": "Release assessment results after the sitting",
    "kind": "C", "module": "Assessment Sessions, Generate and take screens", "score_impact": "No",
    "schema": "2 columns (generated_assessments)", "commits": "f90975e", "date": "2026-12-17",
    "order": "After CR-022-Dec; backend first",
    "spec": "change_requests/CR-023-Dec/CR-023-Dec.md",
    "summary": ("Release or withdraw results from the Sessions tab at any time. Coders see their score and, "
                "for 3 days, the questions they got wrong with the correct answers."),
})

CRS.append({
    "id": "CR-024-Dec", "title": "Release PracticeLab and Auditor results after the batch",
    "kind": "C", "module": "PracticeLab and Auditor batch screens", "score_impact": "No",
    "schema": "4 columns (batches, audit_batches)", "commits": "cf164fe", "date": "2026-12-17",
    "order": "After CR-023-Dec; backend first",
    "spec": "change_requests/CR-024-Dec/CR-024-Dec.md",
    "summary": ("The same Release / Withdraw on the batch screen; works on closed batches; late submitters see "
                "results on submit; the 3-day window counts from the later of submission and release."),
})

CRS.append({
    "id": "CR-025-Dec", "title": "No results workbook for coders or auditors",
    "kind": "C", "module": "Coder and auditor results screens", "score_impact": "No",
    "schema": "None", "commits": "82d5d6b", "date": "2026-12-17",
    "order": "After CR-024-Dec",
    "spec": "change_requests/CR-025-Dec/CR-025-Dec.md",
    "summary": "Export to Excel removed from the coder and auditor results screens, with both routes behind it.",
})

# What a team running THIS SAME Python backend does instead of rebuilding.
# Every CR folder carries code.patch (the complete committed change); applied
# in order to the pre-CR-001 code, all of them reproduce the original app exactly.
SAME_BACKEND = {
    "CR-001": "git am code.patch; run the four checks; deploy.",
    "CR-002": "git am code.patch; deploy. Scores change for new and re-graded E/M sessions.",
    "CR-003": "git am code.patch; deploy. Needs the code sets loaded.",
    "CR-004": "git am code.patch (frontend only); deploy.",
    "CR-005": "git am code.patch; deploy (column added automatically on startup — no manual DDL); check logs for 'Migration DDL failed'; then Code Set Maintenance → Run CMS Ingest; confirm the POA tile.",
    "CR-006": "git am code.patch (frontend only); deploy.",
    "CR-007": "git am code.patch; deploy.",
    "CR-008": "Nothing to apply — read the updated documents.",
    "CR-009": "git am code.patch (frontend only); deploy.",
    "CR-010-Nov": "git am code.patch; deploy. Past E/M results show their diagnoses without a re-grade.",
    "CR-011-Nov": "git am code.patch; deploy. Display only.",
    "CR-012-Nov": "git am code.patch; deploy. Past results repaired on read; no re-grade needed.",
    "CR-001-Dec": "git am code.patch; deploy; re-enable DPO on IP/ED batches that should have it.",
    "CR-002-Dec": "git am code.patch; deploy. Re-grade a session to see it under the new rule.",
    "CR-003-Dec": "git am code.patch; deploy (2 columns added at startup); check logs for 'Migration DDL failed'.",
    "CR-004-Dec": "git am code.patch; deploy.",
    "CR-005-Dec": "git am code.patch; deploy (1 column added at startup); check logs for 'Migration DDL failed'.",
    "CR-006-Dec": "git am code.patch; deploy.",
    "CR-007-Dec": "git am code.patch; deploy (table and 2 columns added at startup); check logs for 'Migration DDL failed'.",
    "CR-008-Dec": "git am code.patch; deploy (table added at startup); route /join/* to index.html if a web server fronts the SPA.",
    "CR-009-Dec": "git am code.patch; deploy.",
    "CR-010-Dec": "git am code.patch; deploy. Backend only.",
    "CR-011-Dec": "git am code.patch; deploy. Display only.",
    "CR-012-Dec": "git am code.patch; deploy. Display only.",
    "CR-013-Dec": "git am code.patch; deploy. Tell trainers: E/M key edits now re-grade.",
    "CR-014-Dec": "git am code.patch; deploy; then Scoring Config > IP-DRG > Re-score: Preview, Apply.",
    "CR-015-Dec": "git am code.patch; deploy. Backend only.",
    "CR-016-Dec": "git am code.patch; deploy; then Scoring Config > E/M > Re-score: Preview, Apply.",
    "CR-017-Dec": "git am code.patch; deploy. Tell trainers: PASS/FAIL follows the average score.",
    "CR-018-Dec": "git am code.patch; deploy. Display only.",
    "CR-019-Dec": "git am code.patch; deploy. The E/M Re-score fills old results.",
    "CR-020-Dec": "git am code.patch; deploy.",
    "CR-021-Dec": "git am code.patch; deploy; then Re-score on the IP-DRG, OP and E/M tabs: Preview, Apply.",
    "CR-022-Dec": "git am code.patch; deploy; then Re-score on the E/M tab: Preview, Apply; a second Preview shows 0.",
    "CR-023-Dec": "git am code.patch; deploy (2 columns added at startup); check logs for 'Migration DDL failed'.",
    "CR-024-Dec": "git am code.patch; deploy (4 columns added at startup); check logs for 'Migration DDL failed'.",
    "CR-025-Dec": "git am code.patch; deploy.",
}

# Proposed and agreed in principle, NOT built. Listed so nothing raised is
# lost; an item moves to CRS when it is built.
BACKLOG = [
    ("B-001", "2026-11-19", "Auditor results review after submission",
     "After submitting, an auditor sees only percentages and counts ('2 missed'), never WHICH "
     "errors they missed, so cannot learn from it. Coders got a full review in CR-001; the "
     "auditor side has no equivalent. Would show each planted error found / missed / corrected "
     "wrongly, with code descriptions, when the trainer has released results.",
     "Logged at the user's request; design to be proposed before building."),
    ("B-002", "2026-11-19", "Text for scanned / image-only charts (OCR)",
     "Chart text comes only from a PDF's embedded text layer, so a scan or an uploaded image has no "
     "text view or sections. OCR would add a server dependency (Tesseract), upload time and memory, "
     "and .NET work for IT.",
     "Deferred: the user reports scanned charts are rare."),
]

# One row per file-level change.
# area: Backend | Frontend | Database | Script | Test | Docs
# it_action: Implement in .NET | Apply patch | Run against your API | None (reference)
CHANGES = [
    # ── CR-001 ──
    ("CR-001", "Backend", "backend/services/practice_review.py", "build_review()", "Added",
     "Builds the review for one chart: sections of rows (item, key, coded, status, note) plus a summary count.",
     "Grading feedback listed only what lost points.",
     "Every key and coder line is listed with Correct / Missed / Extra / Differs.",
     "Implement in .NET", "No", "CR-001 §3, §4.1"),
    ("CR-001", "Backend", "backend/services/practice_review.py", "_code_sections()", "Added",
     "IP/OP/Surgery/ED Facility sections: Principal Dx, Secondary Dx (POA compared), PCS, CPT (modifier and units compared).",
     "—", "Codes compared without dots, case-insensitive, as multisets.",
     "Implement in .NET", "No", "CR-001 §3.2"),
    ("CR-001", "Backend", "backend/services/practice_review.py", "_em_sections() / _mdm_section()", "Added",
     "E/M and ED Profee sections: E/M Level, Diagnoses, CPT, then COPA / Data Review / Risk element by element, or Time.",
     "E/M review fell through the IP/OP layout; a reasoning score like 6.7 of 10 was unexplained.",
     "Each MDM table lists the key's and the coder's elements and says 'Matched m of n'.",
     "Implement in .NET", "No", "CR-001 §3.3, §3.5"),
    ("CR-001", "Backend", "backend/services/practice_review.py", "ELEMENT_LABELS", "Added",
     "Display labels for all 28 MDM elements, worded as on the coder's form.",
     "—", "A test fails per element the grader scores without a label.",
     "Implement in .NET", "No", "CR-001 §3.5"),
    ("CR-001", "Backend", "backend/services/practice_review.py", "review_workbook()", "Added",
     "Two-sheet .xlsx: Summary (one row per chart) and Review (one row per line), colour-coded, frozen header, filters.",
     "No export existed.", "Review downloadable as a formatted workbook.",
     "Implement in .NET", "No", "CR-001 §4.3"),
    ("CR-001", "Backend", "backend/routers/practicelab_pkg/practice_sessions.py", "_build_coder_results()", "Modified",
     "Attaches 'review' to every chart; reads practice_chart_drafts.em_data and em_answer_keys per E/M chart. A builder failure logs and returns review=null.",
     "Response had no review field.",
     "GET .../review, POST .../submit and GET .../by-token/{token} carry charts[].review / results[].review.",
     "Implement in .NET", "No", "CR-001 §4.1"),
    ("CR-001", "Backend", "backend/routers/practicelab_pkg/practice_sessions.py",
     "GET /practicelab/practice-sessions/{session_id}/review/export", "Added",
     "Trainer download of the review workbook.", "—", "200 .xlsx · 404 no session · 400 not submitted.",
     "Implement in .NET", "No", "CR-001 §4.2"),
    ("CR-001", "Backend", "backend/routers/practicelab_pkg/practice_sessions.py",
     "GET /practicelab/practice-sessions/by-token/{token}/review/export", "Added",
     "Coder's own download, gated as the results screen is.", "—",
     "200 .xlsx · 404 unknown token · 400 not submitted · 403 results not released.",
     "Implement in .NET", "No", "CR-001 §4.2"),
    ("CR-001", "Backend", "backend/routers/practicelab_pkg/em_grading.py", "COPA_FIELDS / DR_FIELDS / RISK_FIELDS", "Moved",
     "The three MDM element lists moved from inside grade_em_chart to module constants.",
     "Lists were local to the grader.", "Grader and review read one list. No behaviour change.",
     "None (reference)", "No", "CR-001 §7"),
    ("CR-001", "Backend", "backend/services/excel_style.py", "EXTRA / DIFFER / INFO fills", "Added",
     "Semantic cell fills for Extra (orange), Differs (amber), Info (blue) beside PASS/FAIL.",
     "—", "Workbook result colours come from the shared style module.",
     "Implement in .NET", "No", "CR-001 §4.3"),
    ("CR-001", "Backend", "backend/services/practice_review.py", "_em_sections() — Diagnoses", "Modified",
     "E/M diagnoses shown as ONE 'Diagnoses' section (primary and secondary as rows) instead of separate Primary/Secondary sections. Commit f6198ef.",
     "Dx points sat beside an 'Order only' badge and read as a deduction for order.",
     "One section, one score, a note naming what the points are for. Superseded by CR-002 §4.",
     "None (reference)", "No", "CR-001 §3.4"),
    ("CR-001", "Frontend", "frontend/src/components/SubmissionReview.tsx", "SubmissionReview, ReviewExportButton", "Added",
     "Renders review sections grouped Coding / Reasoning with result badges; Export to Excel button.",
     "—", "Shared by the trainer and coder screens.", "Apply patch", "No", "CR-001 frontend.patch"),
    ("CR-001", "Frontend", "frontend/src/pages/practicelab/BatchDetailView.tsx", "ReviewModal", "Modified",
     "Export button in the header; full review replaces the single PDx line; old error list moved into a collapsed 'Scoring notes' (open when no review).",
     "Errors only; E/M shown in the IP/OP layout.", "Classified review for every specialty.",
     "Apply patch", "No", "CR-001 frontend.patch"),
    ("CR-001", "Frontend", "frontend/src/pages/PracticeSession.tsx", "ResultsView / EMResultCard", "Modified",
     "Coder results show the full review and an export by access code; E/M two-panel summary replaced by sections.",
     "Errors only; E/M as two panels of totals.", "Same review the trainer sees.",
     "Apply patch", "No", "CR-001 frontend.patch"),
    ("CR-001", "Frontend", "frontend/src/api/practicelabApi.ts", "downloadPracticeReview / downloadPracticeReviewByToken", "Added",
     "Literal-path downloads, so check_api_contracts.py can verify them.", "—", "—",
     "Apply patch", "No", "CR-001 frontend.patch"),
    ("CR-001", "Frontend", "frontend/src/api/download.ts", "saveBlob / detailOf", "Modified",
     "saveBlob extracted and detailOf exported for reuse.", "—", "No behaviour change.",
     "Apply patch", "No", "CR-001 frontend.patch"),
    ("CR-001", "Script", "scripts/smoke_deployed.py", "--session <id>", "Added",
     "Checks a submitted session's review shape, MDM explanations and that the export is an .xlsx.",
     "—", "IT runs it against their own API.", "Run against your API", "No", "CR-001 §6"),
    ("CR-001", "Test", "backend/tests/test_practice_review.py", "—", "Added",
     "Review content, E/M worked example, export gates, builder-fault fallback.", "—", "—",
     "None (reference)", "No", "CR-001 §6"),
    ("CR-001", "Test", "backend/tests/test_excel_house_style.py", "WRITERS / SEMANTIC", "Modified",
     "New Excel writer registered; Extra/Differs fills added to the semantic palette.", "—", "—",
     "None (reference)", "No", "—"),
    ("CR-001", "Docs", "CLAUDE.md · docs/README.md · docs/change_requests/", "—", "Added",
     "Change-request convention, register and CR-001 spec.", "—", "—",
     "None (reference)", "No", "—"),
    # ── CR-002 ──
    ("CR-002", "Backend", "backend/routers/practicelab_pkg/em_grading.py", "score_em_dx()", "Added",
     "Primary = half the Dx weight (whole if one key Dx), all or nothing, only when listed first; secondaries share the rest wherever listed; over-coding penalty unchanged.",
     "Dx scored as an order-blind set; primary had no weight.",
     "Primary listed second: 17.5 of 35 instead of 35.",
     "Implement in .NET", "Yes", "CR-002 §2"),
    ("CR-002", "Backend", "backend/routers/practicelab_pkg/em_grading.py", "grade_em_chart() — Dx block", "Modified",
     "Calls score_em_dx(). Applies to E/M and ED Profee.", "Proportional set match.", "Primary-weighted.",
     "Implement in .NET", "Yes", "CR-002 §2"),
    ("CR-002", "Backend", "backend/routers/practicelab_pkg/em_grading.py", "_clean_codes()", "Modified",
     "Removes dots from codes before comparison.",
     "E119 against a key of E11.9 scored as wrong (8.8 of 35 for three correct codes).",
     "Dots ignored, as IP/OP grading does.", "Implement in .NET", "Yes", "CR-002 §1, §2"),
    ("CR-002", "Backend", "backend/services/practice_review.py", "_em_sections() — Diagnoses", "Modified",
     "Primary row correct only when listed first; note gives primary and secondary points; flags a result scored under the earlier rule.",
     "Order shown as not scored.", "Explanation matches the new rule.", "Implement in .NET", "No", "CR-002 §4"),
    ("CR-002", "Test", "backend/tests/test_practice_review.py", "Dx rule tests", "Added",
     "Primary first / second / only / single-Dx key / over-coding / no key Dx / dotless / end-to-end.",
     "—", "Removing the 'listed first' condition fails three tests.", "None (reference)", "Yes", "CR-002 §5"),
    # ── CR-003 ──
    ("CR-003", "Backend", "backend/services/practice_review.py", "describe_review()", "Added",
     "Adds key_desc / coded_desc to every code row (PDx, SDx, Dx, PCS, CPT) of every chart, one lookup per code system per session.",
     "Review rows carried codes only.", "Each code row carries what the code means; silent when unknown or CPT.",
     "Implement in .NET", "No", "CR-003 §3.1"),
    ("CR-003", "Backend", "backend/routers/practicelab_pkg/practice_sessions.py", "_build_coder_results()", "Modified",
     "Calls describe_review() after building reviews.", "—", "Review, submit and by-token responses carry descriptions.",
     "Implement in .NET", "No", "CR-003 §3.1"),
    ("CR-003", "Backend", "backend/services/practice_review.py", "review_workbook()", "Modified",
     "Review sheet gains Key description and Coded description columns; Result moves to column 10.",
     "9 columns, no descriptions.", "11 columns.", "Implement in .NET", "No", "CR-003 §3.2"),
    ("CR-003", "Frontend", "frontend/src/components/SubmissionReview.tsx", "CodeCell / describeFromReview", "Added",
     "Description under each code, clamped to 2 lines, full text on hover; fixed table layout so columns never widen.",
     "Codes only.", "Code + meaning.", "Apply patch", "No", "CR-003 frontend.patch"),
    ("CR-003", "Frontend", "frontend/src/pages/practicelab/BatchDetailView.tsx", "ReviewModal — Scoring notes", "Modified",
     "Passes descriptions from the review to the scoring notes.", "Trainer notes had no descriptions.", "Same descriptions as the coder sees.",
     "Apply patch", "No", "CR-003 frontend.patch"),
    ("CR-003", "Frontend", "frontend/src/pages/practicelab/DRGReviewView.tsx", "DRG findings", "Modified",
     "Findings laid out as a fixed grid with code + description for answer key and coder.",
     "One inline row: 'AK: J18.9  Coder: J15.9'.", "A pay-impacting call made with what each code means.",
     "Apply patch", "No", "CR-003 frontend.patch"),
    ("CR-003", "Frontend", "frontend/src/pages/practicelab/AnswerKeysView.tsx", "Check Codes — CC/MCC panel", "Modified",
     "One fixed-column row per issue with the description; list scrolls inside the panel.",
     "Wrapping chips with codes only.", "Trainer sees what the flagged code is before fixing the key.",
     "Apply patch", "No", "CR-003 frontend.patch"),
    ("CR-003", "Frontend", "frontend/src/pages/auditor/AuditReview.tsx", "Planted errors and over-calls", "Modified",
     "A line per code (claim and correct value) with its description, only where the field is the code.",
     "Codes only.", "Trainer judges the auditor with what each code means.",
     "Apply patch", "No", "CR-003 frontend.patch"),
    ("CR-003", "Frontend", "frontend/src/components/DescribedCodes.tsx", "DescribedCodes", "Added",
     "Render-prop lookup used for hover tooltips on most-missed codes (Results, Insights, by-coder analytics).",
     "Bare codes.", "Description on hover.", "Apply patch", "No", "CR-003 frontend.patch"),
    ("CR-003", "Frontend", "frontend/src/pages/practicelab/{ResultsView,InsightsPanel,PLAnalyticsView}.tsx · styles.ts · auditor/styles.ts", "Most-missed chips; styles", "Modified",
     "Tooltips on most-missed chips; shared styles for the new layouts.", "—", "—", "Apply patch", "No", "CR-003 frontend.patch"),
    # ── CR-004 ──
    ("CR-004", "Frontend", "frontend/src/components/chartDocument.ts", "parseChart()", "Added",
     "Parses extracted page text into documents and sections: ~45-section and 13-document vocabulary, heading-shape rules, inline 'HEADER: text', lists, signatures, wrapped-line joining.",
     "3 of 17 sections on a sample H&P; one bookmark per page; one per label per chart.",
     "15 of 15; 24 sections in 3 documents on a 4-page chart; no false headings on 17 trick lines.",
     "Apply patch", "No", "CR-004 §1-3"),
    ("CR-004", "Frontend", "frontend/src/components/chartDocument.ts", "AID_PATTERNS", "Added",
     "Uncertain-diagnosis and linkage wording patterns for the coding-aid highlight.", "—",
     "Generic wording only, never from an answer key.", "Apply patch", "No", "CR-004 §3"),
    ("CR-004", "Frontend", "frontend/src/components/ChartViewer.tsx", "Text view", "Modified",
     "Navigator of documents and sections with scroll tracking; jump to the exact heading; note styling; Side by side mode; Coding aids toggle; Alt+Up/Down and '/'; remembers mode and section per chart.",
     "Flat chip row of up to one section per page; Image and Text only.",
     "EHR-style reading view.", "Apply patch", "No", "CR-004 §2"),
    # ── CR-005 ──
    ("CR-005", "Database", "code_descriptions", "poa_exempt BOOLEAN (nullable)", "Added",
     "Per-code CMS POA exempt flag; NULL = list not loaded. Added by _add_col on boot.",
     "—", "Column present; verified added to a pre-existing table.", "Run DDL", "No", "CR-005 §4"),
    ("CR-005", "Script", "scripts/ingest_code_sets.py", "poa_urls() / parse_poa_exempt() / stamping", "Added",
     "Loads {FY}-poa-exempt-codes.zip, finds the code column by header, stamps each CM row, then corrects existing IP keys.",
     "No exempt list.", "38,399 FY2027 codes stamped; all matched the CM set.", "Run against your DB", "Yes", "CR-005 §2"),
    ("CR-005", "Script", "scripts/ingest_code_sets.py", "_local() / _from_zip() exclude", "Modified",
     "The CM codes-file lookup excludes names containing 'poa'.",
     "POAexemptCodesFY27.txt in the same folder would have been loaded AS the ICD-10-CM set.",
     "Real CM file read with the POA file beside it.", "Implement in .NET", "No", "CR-005 §2"),
    ("CR-005", "Backend", "backend/services/poa_exempt.py", "exempt_among / list_loaded / normalise_key_poa / correct_existing_keys", "Added",
     "Shared lookup and the key rule: an exempt code's POA is E (IP only); nothing changes when the list is not loaded.",
     "—", "One rule for keys, grading and the generator.", "Implement in .NET", "Yes", "CR-005 §3"),
    ("CR-005", "Backend", "backend/services/grading_engine.py", "IPAnswerKey.poa_exempt / poa_same / _match_sdx_ip / grade_ip / compute_dpo_ip", "Modified",
     "POA on an exempt code is not graded: PDx and SDx match on code; no POA opportunity counted.",
     "A key with Y on an exempt code marked a coder wrong for entering E.",
     "Never a coder error.", "Implement in .NET", "Yes", "CR-005 §3.1"),
    ("CR-005", "Backend", "backend/routers/practicelab_pkg/chart_grading.py · practice_sessions.py", "_grade_chart_for_sp(db=)", "Modified",
     "Builds the key's exempt set from the database; all three callers pass db.", "—", "—",
     "Implement in .NET", "Yes", "CR-005 §3.1"),
    ("CR-005", "Backend", "backend/services/audit_mutation.py · audit_allocation.py", "Corpus.poa_exempt; POA planting and feasibility", "Modified",
     "Never plants a POA error on an exempt code; a chart with only exempt POA lines is not eligible for one.",
     "On an exempt code keyed Y it planted 'N, should be Y'.", "No POA error on an exempt code over 200 seeds.",
     "Implement in .NET", "Yes", "CR-005 §3.2"),
    ("CR-005", "Backend", "backend/routers/practicelab_pkg/config.py", "answer-key upload and editor save", "Modified",
     "Applies normalise_key_poa before storing.", "Trainers picked E by hand.", "Exempt codes stored as E from Excel upload and editor.",
     "Implement in .NET", "Yes", "CR-005 §3.3"),
    ("CR-005", "Backend", "backend/routers/codes.py", "/codes/describe · /codes/status", "Modified",
     "describe returns poa_exempt per code; status returns poa_exempt_loaded.", "—", "—",
     "Implement in .NET", "No", "CR-005 §5"),
    ("CR-005", "Frontend", "frontend/src/components/PoaSelect.tsx", "PoaSelect", "Added",
     "Greyed auto-E POA box for exempt codes; clears an auto-set E when the code changes; re-checks every render.",
     "Plain POA select.", "E set automatically; saved draft verified E on three exempt lines.",
     "Apply patch", "No", "CR-005 §6"),
    ("CR-005", "Frontend", "frontend/src/pages/{PracticeSession,AuditSession}.tsx · practicelab/AnswerKeyEditor.tsx · auditor/AuditKeys.tsx", "POA inputs", "Modified",
     "Coder PDx/SDx, key editor PDx/SDx, auditor add rows and claim lines, authored-error editor use the exempt flag.",
     "Manual E everywhere.", "Auto E, greyed; auditor claim lines follow the revised code.", "Apply patch", "No", "CR-005 §6"),
    ("CR-005", "Frontend", "frontend/src/pages/practicelab/CodeSetMaintenancePanel.tsx", "POA exempt list tile", "Added",
     "Shows the exempt-code count, or red 'not loaded — run the ingest'; the banner calls out a missing list.",
     "A finished ingest gave no confirmation the list loaded.", "Tile reads '38,399 exempt codes' on a FY2027 load.",
     "Apply patch", "No", "CR-005 §5"),
    ("CR-005", "Backend", "backend/routers/codes.py", "/codes/status poa_exempt_codes", "Modified",
     "Adds the exempt-code count (SQL count); needs_attention when CM is loaded without the list.", "—", "—",
     "Implement in .NET", "No", "CR-005 §5"),
    ("CR-005", "Test", "backend/tests/test_poa_exempt.py", "19 tests", "Added",
     "Parse, loader trap, grading, keys incl. Excel upload, generator over 200 seeds, API.", "—", "—",
     "None (reference)", "Yes", "CR-005 §7"),
    # ── CR-006 ──
    ("CR-006", "Frontend", "frontend/src/pages/auditor/AuditBatches.tsx", "Batch list row · Report button", "Modified",
     "Per-row Report button calling GET /auditor/batches/{id}/report.pdf; row becomes role=button div (click/Enter/Space).",
     "No report from the list; had to open the batch.", "Same as PracticeLab's batch list.", "Apply patch", "No", "CR-006"),
    # ── CR-007 ──
    ("CR-007", "Backend", "backend/services/grading_engine.py", "code_family / pair_near_misses / _report_unmatched", "Added",
     "Pairs unmatched key and coder codes of the same family and reports Wrong_Code with both codes; PCS names the differing character.",
     "'Missed Z77.8'; the coder's Z77.9 named nowhere.", "'Wrong code Z77.8 → Z77.9 — same category Z77'.",
     "Implement in .NET", "No", "CR-007 §2"),
    ("CR-007", "Backend", "backend/services/grading_engine.py", "_match_sdx_ip / _match_sdx_op / _match_pcs / _match_cpt", "Modified",
     "Use _report_unmatched instead of reporting every leftover as Missed.", "Missed only.", "Wrong_Code or Missed.",
     "Implement in .NET", "No", "CR-007 §2"),
    ("CR-007", "Backend", "backend/services/practice_review.py", "_set_rows(kind=) · summary.wrong · workbook", "Modified",
     "Review pairs near misses with the grader's function; new 'wrong' status; Wrong code column in the export.",
     "Missed + unrelated Extra rows.", "One Wrong code row.", "Implement in .NET", "No", "CR-007 §3"),
    ("CR-007", "Frontend", "frontend/src/components/SubmissionReview.tsx", "wrong status + summary chip", "Modified",
     "Shows ✗ Wrong code rows and a 'N wrong code' chip.", "—", "—", "Apply patch", "No", "CR-007 §3"),
    ("CR-007", "Script", "scripts/smoke_deployed.py", "REVIEW_STATUSES", "Modified",
     "Accepts the 'wrong' status.", "—", "—", "Run against your API", "No", "CR-007 §4"),
    ("CR-007", "Test", "backend/tests/test_practice_review.py", "near-miss tests", "Added",
     "Z77.8/Z77.9, cross-family, PCS character, CPT, OP SDx, and scores unchanged.", "—", "—",
     "None (reference)", "No", "CR-007 §5"),
    # ── CR-008 ──
    ("CR-008", "Docs", "docs/DATABASE_MIGRATION_RUNBOOK.md", "§8 Reference code sets", "Modified",
     "Adds the POA exempt list: column first, one-time key correction, offline file and name trap, status fields, October re-run, in-app button only where the API implements it.",
     "Load described without the POA list.", "Matches CR-005.", "None (reference)", "No", "CR-008"),
    ("CR-008", "Docs", "docs/CONTAINER_DEPLOYMENT.md · PracticeLab_Container_Deployment.docx", "§9 Reference code sets · Troubleshooting", "Modified",
     "Load repeats each October; POA list named; new troubleshooting row for POA boxes never greyed.",
     "Load called a one-off.", "Rebuilt from _container_docx_build.js.", "None (reference)", "No", "CR-008"),
    # ── CR-009 ──
    ("CR-009", "Frontend", "frontend/src/components/chartDocument.ts", "AID_CATEGORIES / findAids / aidTip / FINAL_DX_SECTIONS", "Added",
     "Seven cue categories, one non-overlapping match pass, setting-aware tooltips, final-diagnosis sections.",
     "Two regexes: uncertain and linkage.", "Seven categories; POA cues on inpatient charts only.", "Apply patch", "No", "CR-009"),
    ("CR-009", "Frontend", "frontend/src/components/ChartViewer.tsx", "Coding aids menu · HighlightedText", "Modified",
     "Toolbar menu with per-category counts, switches and previous/next; thin-underline marks; final-diagnosis emphasis; Esc closes the menu first.",
     "One toggle; filled highlights; legend bar in the document.", "Quiet underlines; menu instead of a bar.", "Apply patch", "No", "CR-009"),
    # ── CR-010-Nov ──
    ("CR-010-Nov", "Backend", "backend/services/practice_review.py", "_em_sections — Diagnoses and CPT", "Modified",
     "Falls back to em_answer_keys and the coder's em_data when the stored lists are empty; 'full credit' only when the score agrees.",
     "Empty section beside 'Dx 23.3 of 35', note claiming full credit.", "Rows shown for old and re-graded results.",
     "Implement in .NET", "No", "CR-010-Nov rules 1-2"),
    ("CR-010-Nov", "Backend", "backend/routers/practicelab_pkg/practice_sessions.py", "regrade_practice_session (E/M)", "Modified",
     "Stores em_dx_ak / em_cpt_ak as submit does.", "Re-grade left the key lists empty.", "Lists stored.",
     "Implement in .NET", "No", "CR-010-Nov rule 3"),
    ("CR-010-Nov", "Test", "backend/tests/test_practice_review.py", "3 tests", "Added",
     "Blanked-list E/M result shows its rows; re-grade stores lists; partial score never says full credit.", "—", "—",
     "None (reference)", "No", "CR-010-Nov"),
    # ── CR-014-Dec to CR-020-Dec ──
    ('CR-014-Dec', 'Backend', 'backend/services/grading_engine.py', 'grade_ip · finalize_ip · _extra_deduction', 'Modified', 'One 100-point scale with DRG; unused sections redistributed; extras 1 pt each, cap 2; half-up rounding; POA-only PDx does not flag.', 'Two scales; extra = key-code share.', 'One scale; capped point deductions.', 'Implement in .NET', 'Yes', 'CR-014-Dec'),
    ('CR-014-Dec', 'Backend', 'backend/routers/practicelab_pkg/chart_grading.py · practice_sessions.py · grading.py', 'apply_drg_decision · regrade_practice_chart · regrade_all_ip · DRG review routes', 'Modified', 'Flagged charts pend; decision re-scores from sections, can change, is logged; re-grade keeps it.', 'DRG added onto a stored percentage; re-grade crashed on reviewed charts.', 'Idempotent decision.', 'Implement in .NET', 'Yes', 'CR-014-Dec'),
    ('CR-014-Dec', 'Backend', 'backend/routers/practicelab_pkg/config.py · database.py · models/practicelab.py', 'PUT /practicelab/config/scoring · POST /practicelab/config/scoring/rescore-ip', 'Added', 'extra_code_points / extra_code_cap (new columns); re-score preview free, apply with passphrase.', '—', 'Settings + Re-score.', 'Implement in .NET', 'Yes', 'CR-014-Dec'),
    ('CR-014-Dec', 'Frontend', 'ScoringConfigView · DRGReviewView · BatchDetailView · PracticeSession · SessionActivity · practicelabApi', 'Extra Codes, Re-score, DRG wording, pending', 'Modified', "Settings and Re-score panel; 'Is the coder's DRG correct?'; score pending shown.", '—', '—', 'Apply patch', 'No', 'CR-014-Dec'),
    ('CR-015-Dec', 'Backend', 'backend/services/session_view_window.py · practice_sessions.py · auditor_pkg/sessions.py', 'assert_view_open', 'Added', 'Submitted codes answer 410 three days after submission.', 'Opened forever.', '3-day window.', 'Implement in .NET', 'No', 'CR-015-Dec'),
    ('CR-016-Dec', 'Backend', 'backend/routers/practicelab_pkg/em_grading.py · practice_sessions.py · chart_grading.py', 'grade_em_chart · score_em_dx · _em_scoring_cfg · regrade_all_em', 'Modified', 'Exact code match; wrong modifier keeps 70%; extras on the inpatient setting; one config loader.', 'Complexity-word match; modifier miss = 0.', 'Code match; 70% modifier credit.', 'Implement in .NET', 'Yes', 'CR-016-Dec'),
    ('CR-016-Dec', 'Backend', 'backend/routers/practicelab_pkg/config.py', 'POST /practicelab/config/scoring/rescore-em', 'Added', 'Re-score E/M and ED Profee results.', '—', 'Preview / Apply.', 'Implement in .NET', 'Yes', 'CR-016-Dec'),
    ('CR-016-Dec', 'Frontend', 'ScoringConfigView · practicelabApi', 'E/M Extra Codes note, Re-score panel', 'Modified', '—', '—', '—', 'Apply patch', 'No', 'CR-016-Dec'),
    ('CR-017-Dec', 'Backend', 'backend/routers/practicelab_pkg/grading.py · analytics.py · batches.py · shared.py', 'coder_verdict · pass_mark · dpo_reported · pool_dpo', 'Modified', "Pass on average score vs the specialty's mark; per-batch DPO report switch; DPO for E/M and ED Profee.", 'Majority of charts; IP/OP mark only.', 'Average vs own mark.', 'Implement in .NET', 'Verdict only', 'CR-017-Dec'),
    ('CR-017-Dec', 'Backend', 'backend/services/pdf_report_service.py · excel_service.py · database.py · models/practicelab.py', 'Coder and batch PDFs, batch Excel', 'Modified', "Tiles and DPO boxes; Coder Scores tab; missed-code descriptions; 'Procedure'; new columns.", '—', '—', 'Implement in .NET', 'No', 'CR-017-Dec'),
    ('CR-017-Dec', 'Frontend', 'ResultsView · CreateBatchView · PLAnalyticsView · practicelabApi', 'DPO switches, tiles', 'Modified', 'Grading Score checkbox removed.', '—', '—', 'Apply patch', 'No', 'CR-017-Dec'),
    ('CR-018-Dec', 'Backend', 'backend/routers/auditor_pkg/analytics.py · batches.py · services/audit_export.py · audit_scoring.py · audit_insights.py · pdf_report_service.py', 'overview pass rate · auditor PDFs · Auditor Scores tab · procedure_label', 'Modified', "Pass rate per auditor; PASS/FAIL; E/M code its own DPO element; 'Procedure'.", 'Per session.', 'Per person.', 'Implement in .NET', 'No', 'CR-018-Dec'),
    ('CR-018-Dec', 'Frontend', 'frontend/src/pages/auditor/AuditAnalytics.tsx', 'Section labels', 'Modified', "'Procedure Score'.", '—', '—', 'Apply patch', 'No', 'CR-018-Dec'),
    ('CR-019-Dec', 'Backend', 'backend/routers/practicelab_pkg/em_grading.py · practice_sessions.py', 'em_code_errors · _sync_grading_result', 'Modified', 'E/M code errors written to grading_feedback.', 'None written.', 'Written as IP/OP.', 'Implement in .NET', 'No', 'CR-019-Dec'),
    ('CR-020-Dec', 'Backend', 'backend/routers/assessment_pkg/sessions.py · take.py', 'POST /assessment/sessions/{session_id}/reactivate · take GET/start', 'Added', "Reopen a never-started expired paper for 8 hours, logged; status 'expired' answers 410.", 'No way back; expired code gave 500.', 'Reactivate.', 'Implement in .NET', 'No', 'CR-020-Dec'),
    ('CR-020-Dec', 'Frontend', 'SessionsView · SessionActivity · assessmentApi', 'Reactivate button', 'Added', 'Confirmation, then reopen.', '—', '—', 'Apply patch', 'No', 'CR-020-Dec'),
    # ── CR-021-Dec ──
    ('CR-021-Dec', 'Backend', 'backend/services/grading_engine.py', 'PARTIAL_CREDIT · _match_cpt · _match_sdx_ip · grade_ip · grade_op · grade_ed_single_path · effective_weights', 'Modified', 'Right code, wrong POA/modifier/pointers/units keeps 70% once per line; OP and ED Single Path redistribute unused sections, charge extras on the inpatient setting, round half-up; a blank ED level drops out.', 'POA and OP modifier 0; pointers/units 50%; extras cancel matches; free weight for empty sections; ED Single Path max 80 with a blank level.', 'One 70% rule; IP scoring rules everywhere.', 'Implement in .NET', 'Yes', 'CR-021-Dec'),
    ('CR-021-Dec', 'Backend', 'backend/routers/practicelab_pkg/em_grading.py', 'grade_em_chart CPT loop', 'Modified', 'Pointers and units keep 70%, as a modifier does.', '50%.', '70%.', 'Implement in .NET', 'Yes', 'CR-021-Dec'),
    ('CR-021-Dec', 'Backend', 'backend/routers/practicelab_pkg/chart_grading.py · config.py', 'regrade_all_op · POST /practicelab/config/scoring/rescore-op', 'Added', 'Extra-code setting taken from the IP config; Re-score for ED Facility, SDS, Surgery, Ancillary and ED Single Path.', '—', 'Preview / Apply.', 'Implement in .NET', 'Yes', 'CR-021-Dec'),
    ('CR-021-Dec', 'Backend', 'backend/routers/practicelab_pkg/grading.py · services/excel_service.py', 'GET /practicelab/batches/{batch_id}/results/export', 'Modified', "Point headings use the batch specialty's weights; ED Single Path level columns; Ancillary Dx only.", 'IP or OP weights only.', 'Per specialty.', 'Implement in .NET', 'No', 'CR-021-Dec'),
    ('CR-021-Dec', 'Frontend', 'ScoringConfigView · practicelabApi', 'OP and ED Single Path rules, Re-score panel', 'Modified', 'Extra-code and 70% rules stated; Re-score on OP and ED Single Path tabs.', '—', '—', 'Apply patch', 'No', 'CR-021-Dec'),
    ('CR-021-Dec', 'Test', 'backend/tests/test_partial_credit_and_op_alignment.py', '29 tests', 'Added', 'Every rule anchored on its number.', '—', '—', 'None (reference)', 'No', 'CR-021-Dec'),
    # ── CR-022-Dec ──
    ('CR-022-Dec', 'Backend', 'backend/routers/practicelab_pkg/practice_sessions.py', '_grade_em_entry · submit_practice_session (E/M)', 'Modified', 'E/M and ED Profee total rounded half-up to a whole number before it is stored and before PASS/FAIL.', 'Stored 89.6, which PostgreSQL wrote as 90; PASS/FAIL judged on 89.6; Re-score never settled.', 'Stored and judged as 90.', 'Implement in .NET', 'Yes', 'CR-022-Dec'),
    ('CR-022-Dec', 'Test', 'backend/tests/test_em_scoring_rules.py', 'test_the_total_is_a_whole_number_and_a_rescore_settles', 'Added', 'Missing one of two diagnoses stores 88; Re-score preview then shows 0 to change.', '—', '—', 'None (reference)', 'No', 'CR-022-Dec'),
    # ── CR-023-Dec ──
    ('CR-023-Dec', 'Schema', 'generated_assessments', 'results_released_at · results_released_by', 'Added', 'When and by whom results were released after the sitting.', '—', 'NULL = not released.', 'Added at startup', 'No', 'CR-023-Dec'),
    ('CR-023-Dec', 'Backend', 'backend/routers/assessment_pkg/sessions.py', 'POST /assessment/{assessment_id}/release-results · /withdraw-results · GET sessions', 'Added', 'Release any time after the first submission; withdraw also turns release-on-submit off; both logged. Sessions list carries the release state and each row its review end.', '—', 'Release / Withdraw.', 'Implement in .NET', 'No', 'CR-023-Dec'),
    ('CR-023-Dec', 'Backend', 'backend/services/assessment_release.py · routers/assessment_pkg/take.py', 'visible_from · wrong_answers · GET /assessment/take/{token}', 'Added', 'Score visible on submit or after release; wrong and unanswered questions with the correct answer (option text, voids skipped, overrides and re-keys applied) for 3 days.', 'Score only, and only if set at generation.', 'Score plus wrong-question review.', 'Implement in .NET', 'No', 'CR-023-Dec'),
    ('CR-023-Dec', 'Frontend', 'SessionsView · GenerateView · TakeAssessmentSession · ReleaseResults · SessionActivity', 'Release results control; coder review list', 'Modified', 'Release / Withdraw in the Sessions toolbar; "Show score to coder" renamed "Release results on submit"; coder sees Questions to review.', '—', '—', 'Apply patch', 'No', 'CR-023-Dec'),
    ('CR-023-Dec', 'Test', 'backend/tests/test_assessment_release_results.py', '13 tests', 'Added', 'Each rule broken on purpose fails a test.', '—', '—', 'None (reference)', 'No', 'CR-023-Dec'),
    # ── CR-024-Dec ──
    ('CR-024-Dec', 'Schema', 'batches · audit_batches', 'results_released_at · results_released_by', 'Added', 'When and by whom a batch released its results.', '—', 'NULL = not released.', 'Added at startup', 'No', 'CR-024-Dec'),
    ('CR-024-Dec', 'Backend', 'backend/routers/practicelab_pkg/practice_sessions.py', 'POST /practicelab/practice-sessions/batch/{batch_id}/release-results · /withdraw-results · by-token · submit', 'Added', 'Batch release; results shown on submit or after release; the 3-day window counts from the later of the two; withdraw in one statement.', 'Set at code issue only.', 'Release any time.', 'Implement in .NET', 'No', 'CR-024-Dec'),
    ('CR-024-Dec', 'Backend', 'backend/routers/auditor_pkg/batches.py · sessions.py', 'POST /auditor/batches/{batch_id}/release-results · /withdraw-results · by-token · submit', 'Added', 'The same rules for auditors.', 'Set at batch creation only.', 'Release any time.', 'Implement in .NET', 'No', 'CR-024-Dec'),
    ('CR-024-Dec', 'Backend', 'backend/routers/practicelab_pkg/chart_grading.py', 'chart_regrade_impact', 'Modified', 'Key-edit warning counts results visible through a release.', 'On-submit only.', 'Both.', 'Implement in .NET', 'No', 'CR-024-Dec'),
    ('CR-024-Dec', 'Frontend', 'BatchDetailView · AuditBatches · auditorApi', 'Release results control', 'Modified', 'Release / Withdraw on the sessions card of both modules; creation checkbox renamed "Release results on submit".', '—', '—', 'Apply patch', 'No', 'CR-024-Dec'),
    ('CR-024-Dec', 'Test', 'backend/tests/test_results_release_batches.py', '13 tests', 'Added', 'Each rule broken on purpose fails a test; withdraw counted at one statement.', '—', '—', 'None (reference)', 'No', 'CR-024-Dec'),
    # ── CR-025-Dec ──
    ('CR-025-Dec', 'Backend', 'backend/routers/practicelab_pkg/practice_sessions.py · auditor_pkg/sessions.py', 'GET .../by-token/{token}/review/export (both)', 'Removed', "A coder or auditor no longer downloads the key against their own work.", 'Workbook once released.', '404.', 'Remove routes', 'No', 'CR-025-Dec'),
    ('CR-025-Dec', 'Frontend', 'PracticeSession · AuditSession · SubmissionReview · practicelabApi · auditorApi', 'Export to Excel on the results screens', 'Removed', 'Button removed from both person-facing screens; the trainer workbook is unchanged.', 'Button shown.', 'No button.', 'Apply patch', 'No', 'CR-025-Dec'),
    ('CR-014-Dec', 'Test', 'backend/tests/test_ip_drg_scoring.py · test_session_view_window.py · test_em_scoring_rules.py · test_reports_dpo.py · test_auditor_reports_alignment.py · test_em_error_tables.py · test_assessment_reactivate.py', '71 tests', 'Added', 'One file per CR, 014 to 020 in that order.', '—', '—', 'None (reference)', 'No', 'CR-014-Dec to CR-020-Dec'),
    # ── CR-013-Dec ──
    ("CR-013-Dec", "Backend", "backend/routers/assessment_pkg/sessions.py", "DELETE /assessment/{assessment_id}/sessions", "Modified",
     "Passphrase; refused once anyone has started (status, start time or saved answer); logged as delete-sessions.",
     "Ungated; refused only after a submission.", "Gated, refused once started, logged.", "Implement in .NET", "No", "CR-013-Dec"),
    ("CR-013-Dec", "Backend", "backend/routers/practicelab_pkg/em_grading.py", "POST /practicelab/em/answer-key", "Modified",
     "Passphrase to change an existing key; 409 when closed batches used it unless regrade_closed; re-grades after saving.",
     "No passphrase, no re-grade.", "Same rules as the IP/OP key edit.", "Implement in .NET", "Yes", "CR-013-Dec"),
    ("CR-013-Dec", "Backend", "backend/routers/practicelab_pkg/chart_grading.py · practice_sessions.py", "regrade_chart_everywhere · _regrade_em_chart · _grade_em_entry", "Modified",
     "Chart-wide re-grade handles E/M from the coder's stored entry, through the same function as the one-session re-grade.",
     "Returned early for E/M.", "Re-grades E/M results.", "Implement in .NET", "Yes", "CR-013-Dec"),
    ("CR-013-Dec", "Frontend", "frontend/src/pages/assessment/SessionsView.tsx · components/SessionActivity.tsx · api/assessmentApi.ts", "Delete Sessions", "Modified",
     "Greyed out once anyone has started; confirm panel with passphrase; 'Codes deleted' in the activity list.",
     "Browser confirm, no passphrase.", "Guarded delete.", "Apply patch", "No", "CR-013-Dec"),
    ("CR-013-Dec", "Frontend", "frontend/src/pages/practicelab/EMAnswerKeysView.tsx · AnswerKeyEditor.tsx · components/KeyImpactNotice.tsx · api/practicelabApi.ts", "E/M key save", "Modified",
     "Shows what an edit re-grades, asks for the passphrase, handles closed batches; impact notice shared with IP/OP.",
     "Plain save.", "Save & re-grade.", "Apply patch", "No", "CR-013-Dec"),
    ("CR-013-Dec", "Test", "backend/tests/test_assessment_delete_sessions.py · test_em_key_regrade.py", "10 tests", "Added",
     "Delete guarded and logged; E/M edit re-grades, needs passphrase, respects closed batches.", "—", "—", "None (reference)", "No", "CR-013-Dec"),
    # ── CR-012-Dec ──
    ("CR-012-Dec", "Backend", "backend/routers/assessment_pkg/analytics.py", "AFilters.specialty · sessions_carrying · assessments_carrying · overview · by-topic · question-signals · coder-matrix(.xlsx) · by-batch · batch-drill · batch-report.pdf · batch-tni.xlsx", "Modified",
     "Optional specialty parameter: sessions whose paper carried it, its answers only; whole-paper figures returned null.",
     "No specialty filter.", "Specialty accuracy in place of pass rate and score.", "Implement in .NET", "No", "CR-012-Dec"),
    ("CR-012-Dec", "Backend", "backend/services/assessment_tni.py · assessment_tni_export.py · pdf_report_service.py · excel_service.py", "build_tni(specialty) · tni_workbook title · batch PDF specialty view · export_grid(overall)", "Modified",
     "TNI reads only the specialty's questions; PDF verdict on its accuracy; matrix export without Overall.",
     "Whole batch only.", "Specialty-scoped outputs, labelled.", "Implement in .NET", "No", "CR-012-Dec"),
    ("CR-012-Dec", "Frontend", "frontend/src/pages/assessment/analytics/FilterBar · OverviewTab · BatchAnalysisTab · BySpecialtyTab · CoderMatrixTab · QuestionSignalsTab · AnalyticsView · api/assessmentApi", "Specialty picker and per-tab views", "Modified",
     "Picker beside period/batch (alone on Batches); tabs hide whole-paper figures; Question Signals' own dropdown removed.",
     "No specialty filter.", "Filtered views.", "Apply patch", "No", "CR-012-Dec"),
    ("CR-012-Dec", "Test", "backend/tests/test_assessment_specialty_filter.py", "8 tests", "Added",
     "Every reader follows the specialty; By Specialty never narrowed; unknown specialty empties the window.", "—", "—", "None (reference)", "No", "CR-012-Dec"),
    # ── CR-011-Dec ──
    ("CR-011-Dec", "Backend", "backend/services/assessment_tni.py", "build_tni · _insights · limited_text · GAP_TEXT", "Modified",
     "Band whenever answered; limited tag; 'recheck' action; progress cells limited under 3 answers.",
     "'low_evidence' band, no action.", "Banded and tagged.", "Implement in .NET", "No", "CR-011-Dec"),
    ("CR-011-Dec", "Backend", "backend/services/pdf_report_service.py · assessment_tni_export.py · routers/assessment_pkg/analytics.py", "_batch_tni_section · tni_workbook · batch-drill topic_summary", "Modified",
     "PDF and workbook show Limited data; workbook Evidence column; topic_summary carries limited.",
     "'Not enough evidence' bucket.", "Limited data tag.", "Implement in .NET", "No", "CR-011-Dec"),
    ("CR-011-Dec", "Frontend", "frontend/src/pages/assessment/analytics/TniPanel.tsx", "Topic cards · chips · progress grid", "Modified",
     "Grey 'Limited data · N answers, M questions' tag; limited progress cells; bucket removed.",
     "'Not enough evidence yet' section.", "Tag beside the band.", "Apply patch", "No", "CR-011-Dec"),
    ("CR-011-Dec", "Test", "backend/tests/test_assessment_tni.py", "3 tests", "Added/Modified",
     "Thin topic banded and tagged; enough evidence untagged; small batch limited in grid, PDF and workbook.", "—", "—", "None (reference)", "No", "CR-011-Dec"),
    # ── CR-010-Dec ──
    ("CR-010-Dec", "Backend", "backend/services/session_tokens.py", "unique_tokens", "Added",
     "Draws n codes, checks them in one query per 500, redraws clashes.", "—", "Bulk unique codes.", "Implement in .NET", "No", "CR-010-Dec"),
    ("CR-010-Dec", "Backend", "backend/routers/auditor_pkg/batches.py", "POST /auditor/batches/{batch_id}/run-allocation", "Modified",
     "Codes drawn through unique_tokens.", "No uniqueness check: a clash failed the allocation.", "Clash redrawn.", "Implement in .NET", "No", "CR-010-Dec"),
    ("CR-010-Dec", "Backend", "backend/routers/practicelab_pkg/practice_sessions.py · assessment_pkg/generation.py · assessment_pkg/sessions.py", "generate-tokens · /assessment/generate · /assessment/sessions/create", "Modified",
     "Bulk code draw and multi-row INSERTs.", "~3 round trips per person.", "Fixed statement count.", "Implement in .NET", "No", "CR-010-Dec"),
    ("CR-010-Dec", "Test", "backend/tests/test_code_generation_scale.py", "7 tests", "Added",
     "Forced clash; no repeats; 3 vs 40 people equal statements.", "—", "—", "None (reference)", "No", "CR-010-Dec"),
    # ── CR-009-Dec ──
    ("CR-009-Dec", "Backend", "backend/services/assessment_tni.py · assessment_tni_export.py", "build_tni · tni_workbook", "Added",
     "One server-side TNI: bands, evidence, merged topics, suspect questions, gap type, coder actions, progress; workbook.",
     "—", "One build feeds screen, PDF and workbook.", "Implement in .NET", "No", "CR-009-Dec"),
    ("CR-009-Dec", "Backend", "backend/routers/assessment_pkg/analytics.py", "batch-drill/{batch_name} · GET /analytics/batch-tni.xlsx", "Modified",
     "Drill returns tni and amber_at; weak/strong at 85; topic names merged in every topic reader; new workbook route.",
     "Coaching bands; topics split by spelling.", "RAG 85/75 from the TNI.", "Implement in .NET", "No", "CR-009-Dec"),
    ("CR-009-Dec", "Backend", "backend/services/pdf_report_service.py", "_batch_tni_section · _rag_cell · coder strong/weak", "Modified",
     "Batch PDF TNI section replaces TNI and Topic Accuracy; coder PDF on 85/75.", "Pass mark / 80 thresholds.", "RAG bands.",
     "Implement in .NET", "No", "CR-009-Dec"),
    ("CR-009-Dec", "Frontend", "frontend/src/pages/assessment/analytics/TniPanel.tsx · BatchAnalysisTab · ByTopicTab · CoderHistoryTab · AssessmentDrillTab · helpers",
     "TNI panel · topic colours · TNI (.xlsx) button", "Added/Modified", "New TNI panel; every topic colour on 85/75.",
     "Topic colours on the score scale.", "RAG bands.", "Apply patch", "No", "CR-009-Dec"),
    ("CR-009-Dec", "Test", "backend/tests/test_assessment_tni.py", "14 tests", "Added",
     "Bands, evidence, merging, suspect questions, gaps, actions, progress, workbook, PDF.", "—", "—", "None (reference)", "No", "CR-009-Dec"),
    # ── CR-008-Dec ──
    ("CR-008-Dec", "Database", "backend/models/access.py", "join_windows", "Added",
     "New ORM table, built by create_all.", "—", "Created at startup.", "Run DDL", "No", "CR-008-Dec"),
    ("CR-008-Dec", "Backend", "backend/routers/join.py · services/join_link.py · main.py", "/joining/manage/{module}/{batch_id} (open, close) · /joining/{link_code}", "Added",
     "Open/close joining (new link and PIN each time, 12 h max); look up a person's own code by Employee ID + PIN; every attempt logged.",
     "Codes handed out by hand only.", "Link + PIN shows the person their own code.", "Implement in .NET", "No", "CR-008-Dec"),
    ("CR-008-Dec", "Frontend", "frontend/src/pages/JoinPage.tsx · components/JoinPanel.tsx · api/joinApi.ts · App.tsx · three batch screens",
     "/join/:code page · Join panel", "Added", "Public join page; trainer panel in all three batch screens.", "—", "—",
     "Apply patch; route /join/* to index.html", "No", "CR-008-Dec"),
    ("CR-008-Dec", "Test", "backend/tests/test_join_link.py", "join link", "Added",
     "Lookup, wrong PIN, closed/expired, new link on reopen, second browser flagged, nothing created.", "—", "—", "None (reference)", "No", "CR-008-Dec"),
    # ── CR-007-Dec ──
    ("CR-007-Dec", "Database", "backend/models/access.py · database.py · models/assessment.py",
     "session_events · assessment_sessions.active_device, last_seen_at", "Added",
     "New ORM table; two nullable columns via _add_col.", "—", "Added at startup.", "Run DDL", "No", "CR-007-Dec"),
    ("CR-007-Dec", "Backend", "backend/routers/assessment_pkg/sessions.py · take.py", "release · reissue · sessions/add · session-events · _claim",
     "Added/Modified", "Assessment one-device lock on start, save and submit; release; reissue; late candidates; activity list.",
     "No lock on assessment papers.", "One browser per paper; trainer releases.", "Implement in .NET", "No", "CR-007-Dec"),
    ("CR-007-Dec", "Backend", "backend/routers/auditor_pkg/batches.py · sessions.py", "batches/{id}/auditors · sessions/{id}/reissue · session-events · late_auditors",
     "Added/Modified", "Add late auditors into the current cycle; reissue; claim on save and submit; activity list.",
     "Claim on open only.", "Claim on open, save and submit.", "Implement in .NET", "No", "CR-007-Dec"),
    ("CR-007-Dec", "Backend", "backend/routers/practicelab_pkg/batches.py · practice_sessions.py", "practice-sessions/{id}/reissue · session-events · submit",
     "Added/Modified", "Reissue; claim on submit; activity list; added_by recorded.", "Claim on open only.", "Claim on open and submit.",
     "Implement in .NET", "No", "CR-007-Dec"),
    ("CR-007-Dec", "Backend", "backend/services/session_events.py · session_tokens.py · assessment_late.py", "record · unique_token · add_people", "Added",
     "One activity log; module-format tokens; late papers drawn from the assessment's own questions.", "—", "—",
     "Implement in .NET", "No", "CR-007-Dec"),
    ("CR-007-Dec", "Frontend", "frontend/src/components/SessionActivity.tsx · AddLatePerson.tsx · three batch screens · PracticeSession · TakeAssessmentSession",
     "Release / New code / Add late · access activity · device on save and submit", "Added/Modified",
     "Same three actions on every batch screen; lists search and scroll.", "—", "—", "Apply patch", "No", "CR-007-Dec"),
    ("CR-007-Dec", "Test", "backend/tests/test_assessment_device_lock.py · test_auditor_device_release.py · test_session_reissue.py · test_late_people.py",
     "4 files", "Added", "Lock, release, reissue, late people.", "—", "—", "None (reference)", "No", "CR-007-Dec"),
    # ── CR-006-Dec ──
    ("CR-006-Dec", "Frontend", "frontend/src/pages/auditor/AuditAnalytics.tsx", "Matrix tab", "Modified",
     "Search past a dozen; a page at a time.", "Every auditor, unbounded.", "Bounded.", "Apply patch", "No", "CR-006-Dec"),
    # ── CR-005-Dec ──
    ("CR-005-Dec", "Database", "backend/database.py · models/assessment.py", "assessment_responses.voided", "Added",
     "BOOLEAN NOT NULL DEFAULT FALSE via _add_col.", "—", "Added at startup.", "Run DDL", "No", "CR-005-Dec"),
    ("CR-005-Dec", "Backend", "backend/services/assessment_rekey.py · export.py", "POST /{assessment_id}/question/{question_id}/change", "Added",
     "Re-key by option text or void a question on every paper of one assessment; re-grade submitted papers.",
     "A wrong key could not be corrected after generation.", "Corrected once for the whole assessment.", "Implement in .NET",
     "Yes (only when a trainer corrects)", "CR-005-Dec"),
    ("CR-005-Dec", "Backend", "backend/services/assessment_question_summary.py · export.py", "GET /{assessment_id}/question-summary · responses export sheets",
     "Added", "Who answered each question right, wrong (with choice) or skipped; two new export sheets; pass mark colour.",
     "Row colour fixed at 80.", "Paper's own pass mark.", "Implement in .NET", "No", "CR-005-Dec"),
    ("CR-005-Dec", "Backend", "backend/services/assessment_scoring.py · analytics.py · take.py", "answered() · is_voided · _TRAINER_ONLY_FIELDS",
     "Modified", "A voided answer counts for no one; never sent to a coder.", "—", "—", "Implement in .NET", "Yes (voided answers)", "CR-005-Dec"),
    ("CR-005-Dec", "Frontend", "frontend/src/pages/assessment/analytics/QuestionDetail.tsx · AssessmentDrillTab.tsx · SessionsView.tsx",
     "question detail · VOIDED / KEY CORRECTED badges", "Added/Modified", "Open a question; correct or void it.", "—", "—",
     "Apply patch", "No", "CR-005-Dec"),
    ("CR-005-Dec", "Test", "backend/tests/test_assessment_question_rekey.py", "rekey/void", "Added",
     "Re-key by text, void/unvoid, override precedence, mid-paper coder, statement count.", "—", "—", "None (reference)", "Yes", "CR-005-Dec"),
    # ── CR-004-Dec ──
    ("CR-004-Dec", "Backend", "backend/routers/practicelab_pkg/grading.py · analytics.py · practice_sessions.py",
     "batch results · coder summary · _build_coder_results(for_trainer)", "Modified",
     "Trainer DPO always where computed; use_dpo kept as the switch; dpo_shown/dpo_to_coders added.",
     "Switch hid DPO from trainers too.", "Trainers always see it.", "Implement in .NET", "No", "CR-004-Dec"),
    ("CR-004-Dec", "Frontend", "frontend/src/pages/practicelab/ResultsView.tsx · CreateBatchView.tsx", "DPO banner · create form", "Modified",
     "Banner controls coder visibility; checkbox explains.", "Banner offered to 'show' DPO to the trainer.", "Coder switch.",
     "Apply patch", "No", "CR-004-Dec"),
    # ── CR-003-Dec ──
    ("CR-003-Dec", "Database", "backend/database.py · models/auditor.py", "audit_chart_drafts.flagged · audit_batches.use_dpo", "Added",
     "Two BOOLEAN NOT NULL DEFAULT FALSE columns via _add_col.", "—", "Added at startup.", "Run DDL", "No", "CR-003-Dec"),
    ("CR-003-Dec", "Backend", "backend/routers/auditor_pkg/sessions.py", "submit · by-token · review · exports · report.pdf", "Modified",
     "Results/summary only when released; DPO only when batch use_dpo; coder-shaped review; notes; flag; new exports.",
     "Summary sent unreleased; error-only list; no exports.", "Gated, coder-shaped, exportable.", "Implement in .NET", "No", "CR-003-Dec §2"),
    ("CR-003-Dec", "Backend", "backend/services/audit_review.py · audit_insights.py · performance_summary.py", "new", "Added",
     "Auditor review builder; missed codes/areas; closing summary writer.", "—", "—", "Implement in .NET", "No", "CR-003-Dec §2, §4"),
    ("CR-003-Dec", "Backend", "backend/services/excel_style.py · excel_service.py · audit_export.py · practice_review.py", "all workbooks", "Modified",
     "House layout; rebuilt PL batch results; notes; auditor review/batch list; combined analytics workbook.",
     "Three styles, row-1 headers, raw grader lines, 0 for NA.", "One layout, basis, NA.", "Implement in .NET", "No", "CR-003-Dec §3"),
    ("CR-003-Dec", "Backend", "backend/services/pdf_report_service.py", "coder and auditor reports", "Modified",
     "Coder verdict scales and pass marks; DPO breakdowns; auditor depth; closing Summary.", "Thin auditor reports.", "Matching depth.",
     "Implement in .NET", "No", "CR-003-Dec §4"),
    ("CR-003-Dec", "Backend", "backend/routers/auditor_pkg/analytics.py · batches.py", "topics · matrix · batches/export.xlsx · batches/{id}/dpo", "Added",
     "Topics and Matrix; batch list export; DPO switch.", "—", "—", "Implement in .NET", "No", "CR-003-Dec §2, §5"),
    ("CR-003-Dec", "Frontend", "frontend/src (SessionShell, SubmissionReview, AuditSession, PracticeSession, auditor pages, PLAnalyticsView)", "screens", "Modified",
     "Shared session pieces; review parity; notes; DPO strip; switches; export labels.", "Two drifted copies.", "One standard.",
     "Apply patch", "No", "CR-003-Dec"),
    # ── CR-002-Dec ──
    ("CR-002-Dec", "Backend", "backend/services/grading_engine.py", "compute_dpo_ip — POA", "Modified",
     "Exempt codes count as POA opportunities that cannot be wrong.", "Exempt codes skipped.", "Counted as correct.",
     "Implement in .NET", "Yes", "CR-002-Dec rule 1"),
    ("CR-002-Dec", "Backend", "backend/services/audit_scoring.py", "score_review · _attribute_scores", "Modified",
     "Overall = lines + POA; POA error not a line defect; exempt counted.", "POA reported, not in overall.", "In overall.",
     "Implement in .NET", "Yes", "CR-002-Dec rules 2-3"),
    # ── CR-001-Dec ──
    ("CR-001-Dec", "Backend", "backend/database.py", "_run_migrations — use_dpo clean-up", "Modified",
     "Non-DPO list carries enum names and values.", "Every boot cleared DPO on IP-DRG, ED Facility, ED Single Path.",
     "Only Edits, Denials, E/M, ED Profee cleared.", "Check equivalent boot step", "No", "CR-001-Dec"),
    ("CR-001-Dec", "Test", "backend/tests/test_boot_keeps_dpo.py", "1 test", "Added",
     "Boots twice over a DPO batch of every specialty; fails on the old statement.", "—", "—",
     "None (reference)", "No", "CR-001-Dec"),
    # ── CR-012-Nov ──
    ("CR-012-Nov", "Backend", "backend/routers/practicelab_pkg/practice_sessions.py", "_upsert_practice_result", "Modified",
     "E/M decided by specialty, not by an E/M form being present.", "Blank form on every chart stored empty SDx/CPT lists.", "Lists stored for every specialty.",
     "Implement in .NET", "No", "CR-012-Nov rule 1"),
    ("CR-012-Nov", "Backend", "backend/routers/practicelab_pkg/practice_sessions.py", "_build_coder_results", "Modified",
     "Empty stored lists repaired from draft and answer key; PDx POA both sides added.", "Review sections absent.", "Sections present for past results.",
     "Implement in .NET", "No", "CR-012-Nov rules 3-4"),
    ("CR-012-Nov", "Backend", "backend/services/practice_result_lists.py", "pick", "Added",
     "One repair rule for every reader of the stored lists.", "—", "—", "Implement in .NET", "No", "CR-012-Nov rule 3"),
    ("CR-012-Nov", "Backend", "backend/services/audit_observations.py", "load_observations · observations_for_charts", "Modified",
     "Read the coder's lists through the repair.", "Invented 'missed' plantings for coded CPT; dropped extras.", "Plantings match what coders did.",
     "Implement in .NET", "No", "CR-012-Nov rule 3"),
    ("CR-012-Nov", "Backend", "backend/routers/practicelab_pkg/analytics.py", "GET /analytics/specificity", "Modified",
     "Coder SDx read through the repair.", "Secondary drops missing.", "Counted.", "Implement in .NET", "No", "CR-012-Nov rule 3"),
    ("CR-012-Nov", "Backend", "backend/services/practice_review.py", "_code_sections · _poa_note · _mark_exempt", "Modified",
     "PDx POA shown and judged; exempt (POA E) rows never differ and say 'POA exempt (CMS) — not graded'.", "PDx POA never shown; exempt silent.", "Shown.",
     "Implement in .NET", "No", "CR-012-Nov rules 4-5"),
    ("CR-012-Nov", "Frontend", "frontend/src/pages/PracticeSession.tsx", "Entry loader", "Modified",
     "E/M form created only for E/M and ED Profee charts.", "Blank E/M form on every chart.", "Only where it belongs.", "Apply patch", "No", "CR-012-Nov rule 2"),
    ("CR-012-Nov", "Test", "backend/tests/test_specialty_flow.py", "17 tests", "Added",
     "Every code specialty with the real screen payload; all fail before the fix.", "—", "—", "None (reference)", "No", "CR-012-Nov"),
    # ── CR-011-Nov ──
    ("CR-011-Nov", "Backend", "backend/services/practice_review.py", "_code_sections · _cpt_note · _set_rows · review_workbook", "Modified",
     "PDx POA mismatch, CPT pointer mismatch and wrong ED level become review rows; key lines carry weight CC/MCC (screen badge, Excel key cell).",
     "Those four facts only in the Scoring notes; PDx with wrong POA read Correct.", "Every fact on the row it concerns.",
     "Implement in .NET", "No", "CR-011-Nov rules 1-4"),
    ("CR-011-Nov", "Frontend", "frontend/src/components/SubmissionReview.tsx · theme.ts", "SubmissionReview · ReviewHeader · REVIEW_STATUS", "Modified",
     "Correct rows fold per section; zero chips hidden; one header and one colour set.", "All rows open; per-screen headers and colours.", "One standard.",
     "Apply patch", "No", "CR-011-Nov"),
    ("CR-011-Nov", "Frontend", "frontend/src/pages/practicelab/BatchDetailView.tsx · pages/PracticeSession.tsx", "Review modal · coder results", "Modified",
     "Scoring notes block removed (kept only as fallback when no review); shared header.", "Rows plus Scoring notes repeating them.", "Rows only.",
     "Apply patch", "No", "CR-011-Nov"),
    ("CR-011-Nov", "Frontend", "frontend/src/pages/practicelab/ResultsView.tsx · pages/auditor/AuditReview.tsx", "Batch results expand · auditor review", "Modified",
     "Batch expand uses the grouped findings renderer; auditor review uses the shared colours and folds found-and-corrected lines.",
     "Own list style and colours.", "Shared renderer and colours.", "Apply patch", "No", "CR-011-Nov"),
    ("CR-011-Nov", "Test", "backend/tests/test_practice_review.py", "4 tests", "Added",
     "One per rule; each fails without it.", "—", "—", "None (reference)", "No", "CR-011-Nov"),
    ("CR-003", "Test", "backend/tests/test_practice_review.py", "Description tests", "Added",
     "Descriptions on review rows and export columns; unknown codes silent; E/M level and MDM never described.", "—", "—",
     "None (reference)", "No", "CR-003 §5"),
    ("CR-002", "Database", "—", "—", "None",
     "No schema change. Stored scores are not rescored; Re-grade applies the rule per session.",
     "—", "—", "None (reference)", "Yes", "CR-002 §3"),
]

_ids = {c["id"] for c in CRS}
for row in CHANGES:
    assert row[0] in _ids, "change row names unknown CR %s" % row[0]
    assert len(row) == 11, "change row has %d fields, expected 11: %r" % (len(row), row[:3])
for c in CRS:
    assert os.path.exists(os.path.join(HERE, c["spec"])), "missing spec %s" % c["spec"]
    assert any(r[0] == c["id"] for r in CHANGES), "%s has no change rows" % c["id"]

# ── Workbook ──────────────────────────────────────────────────────────────────

NAVY, ACCENT = "1F3864", "2E75B6"
HEAD = PatternFill("solid", fgColor=NAVY)
WHITE = Font(color="FFFFFF", bold=True, size=10)
THIN = Side(style="thin", color="D9D9D9")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
INPUT = PatternFill("solid", fgColor="FFFDE7")
YES = PatternFill("solid", fgColor="FFF1F2")


def _table(ws, header_row, headers, rows, widths):
    for i, h in enumerate(headers, 1):
        c = ws.cell(row=header_row, column=i, value=h)
        c.fill, c.font = HEAD, WHITE
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[header_row].height = 30
    for r in rows:
        ws.append(list(r))
    for row in ws.iter_rows(min_row=header_row + 1, max_row=ws.max_row):
        for c in row:
            c.border = BORDER
            c.alignment = Alignment(vertical="top", wrap_text=True)
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = ws.cell(row=header_row + 1, column=1)
    ws.auto_filter.ref = "A%d:%s%d" % (header_row, get_column_letter(len(headers)), ws.max_row)


def _title(ws, text, sub):
    ws["A1"] = text
    ws["A1"].font = Font(bold=True, size=14, color=NAVY)
    ws["A2"] = sub
    ws["A2"].font = Font(italic=True, size=9, color="595959")


def _month(iso_date: str) -> str:
    """'2026-11-19' -> 'Nov 2026'. CRs are numbered by month, restarting each
    month (CR-YYYY-MM-NN from the tenth November change on)."""
    d = _dt.date.fromisoformat(iso_date)
    return d.strftime("%b %Y")


def build():
    wb = Workbook()

    # Read Me
    rm = wb.active
    rm.title = "Read Me"
    _title(rm, "PracticeLab — Change Register", "Built %s from docs/_change_register_build.py" % BUILT)
    lines = [
        ("What this is", "Every change made to the original PracticeLab application since the migration, for the IT team to carry into the migrated deployment."),
        ("Start here", "This workbook is the INDEX of every change: what changed, where, and what you must do. The step-by-step detail for each change is in docs/change_requests/CR-NNN/CR-NNN.md, next to its patch files."),
        ("Two routes", "Each CR works for either kind of deployment. (A) Same Python backend as the original app: apply code.patch from the CR folder (git am), in CR order, and deploy — schema columns are added automatically on startup. Applied in order to the pre-CR-001 code, all patches reproduce the original app exactly. (B) Backend rebuilt in another language (e.g. .NET): implement the rules in CR-NNN.md, apply frontend.patch to the unchanged React frontend, and run any DDL listed. The Register's 'If same Python backend' column gives route A's action per CR."),
        ("One-off actions", "CR-005 needs the POA exempt list loaded once (and every October): route A uses Code Set Maintenance → Run CMS Ingest after deploying; route B adds the column first, then runs scripts/ingest_code_sets.py --write against its database."),
        ("Register", "One row per change request (CR). The grey-yellow columns are yours: status, owner, dates, notes."),
        ("Backlog", "Items raised and agreed in principle but not built yet."),
        ("Change Detail", "One row per file-level change. Filter 'IT action' for what you must build, or 'Score impact' for anything that moves scores."),
        ("Full specification", "docs/change_requests/CR-NNN/CR-NNN.md — the business rules, API contract and acceptance tests. This workbook indexes it; the CR file is the authority."),
        ("Order", "Within a CR marked Kind C, implement the backend before applying the frontend patch: the frontend is shared, and a patch calling new backend behaviour breaks your deployment until it exists. CRs apply in number order."),
        ("Numbering", "Changes are numbered by month, restarting each month: CR-NNN-Mon (e.g. CR-010-Nov; December starts at CR-001-Dec). CR-001 to CR-009 are November 2026's first nine. The ID has no year, so the Month column carries it (Nov 2026). From CR-010-Nov on, each change also has its own pull request link."),
        ("Kinds", "A frontend only · B backend only · C both · D schema."),
        ("Verify", "python3 scripts/smoke_deployed.py --base <your API> [--session <submitted session id>]"),
        ("Python code", "Reference reading only — never port it line by line."),
    ]
    for i, (k, v) in enumerate(lines, start=4):
        rm.cell(row=i, column=1, value=k).font = Font(bold=True, size=10)
        c = rm.cell(row=i, column=2, value=v)
        c.alignment = Alignment(wrap_text=True, vertical="top")
    rm.column_dimensions["A"].width = 20
    rm.column_dimensions["B"].width = 110

    # Register
    rg = wb.create_sheet("Register")
    _title(rg, "Change requests", "Built %s · grey-yellow columns are for the IT team" % BUILT)
    heads = ["CR", "Month", "Title", "Kind", "Module", "Score impact", "Schema", "Commits", "Date",
             "Apply order", "Summary", "Spec file", "If same Python backend",
             "Backend (.NET)", "Frontend patch", "Verified by IT", "IT owner", "Done on", "IT notes"]
    rows = [(c["id"], _month(c["date"]), c["title"], c["kind"], c["module"], c["score_impact"], c["schema"],
             c["commits"], c["date"], c["order"], c["summary"], "docs/" + c["spec"],
             SAME_BACKEND.get(c["id"], ""),
             "N/A" if c["kind"] in ("A", "Docs") else "Not started",
             "Not started" if c["kind"] in ("A", "C", "C+D") else "N/A",
             "Not started", "", "", "") for c in CRS]
    _table(rg, 4, heads, rows, [11, 10, 40, 6, 24, 9, 9, 16, 11, 18, 60, 30, 44, 14, 14, 14, 14, 11, 30])
    dv = DataValidation(type="list", formula1='"Not started,In progress,Done,Blocked,N/A"', allow_blank=True)
    rg.add_data_validation(dv)
    last = rg.max_row
    dv.add("N5:P%d" % last)
    for row in rg.iter_rows(min_row=5, max_row=last, min_col=14, max_col=19):
        for c in row:
            c.fill = INPUT
            c.border = BORDER
    for r in range(5, last + 1):
        if rg.cell(row=r, column=6).value == "Yes":
            rg.cell(row=r, column=6).fill = YES
            rg.cell(row=r, column=6).font = Font(bold=True, color="991B1B")

    # Change Detail
    cd = wb.create_sheet("Change Detail")
    _title(cd, "Change detail — one row per file-level change", "Built %s" % BUILT)
    heads = ["CR", "#", "Area", "File", "Function / route / component", "Change",
             "What changed", "Before", "After", "IT action", "Score impact", "Spec ref"]
    rows, n = [], {}
    for r in CHANGES:
        n[r[0]] = n.get(r[0], 0) + 1
        rows.append((r[0], n[r[0]], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9], r[10]))
    _table(cd, 4, heads, rows, [9, 5, 10, 38, 34, 10, 60, 40, 40, 20, 9, 16])
    for r in range(5, cd.max_row + 1):
        if cd.cell(row=r, column=11).value == "Yes":
            cd.cell(row=r, column=11).fill = YES
            cd.cell(row=r, column=11).font = Font(bold=True, color="991B1B")

    bl = wb.create_sheet("Backlog")
    _title(bl, "Proposed, not built", "Built %s · an item moves to the Register when it is built" % BUILT)
    _table(bl, 4, ["Item", "Raised", "Title", "What and why", "Status"], BACKLOG, [8, 11, 34, 90, 40])

    wb.save(OUT)
    return OUT


# ── REGISTER.md table ─────────────────────────────────────────────────────────

START, END = "<!-- register:start -->", "<!-- register:end -->"


def write_register_md():
    lines = [START,
             "| CR | Month | Title | Kind | Score impact | Schema | Commits | Apply order |",
             "|---|---|---|---|---|---|---|---|"]
    for c in CRS:
        rel = c["spec"].replace("change_requests/", "")
        lines.append("| [%s](%s) | %s | %s | %s | %s | %s | `%s` | %s |" % (
            c["id"].replace("CR-", ""), rel, _month(c["date"]), c["title"], c["kind"], c["score_impact"],
            c["schema"], c["commits"], c["order"]))
    lines.append("")
    lines.append("Built %s by `docs/_change_register_build.py`, which also writes "
                 "`docs/PracticeLab_Change_Register.xlsx` — the detailed version, with one "
                 "row per file-level change and the columns IT uses to track progress." % BUILT)
    if BACKLOG:
        lines.append("")
        lines.append("**Backlog: proposed, not built**")
        lines.append("")
        lines.append("| Item | Title | Status |")
        lines.append("|---|---|---|")
        for b in BACKLOG:
            lines.append("| %s | %s | %s |" % (b[0], b[2], b[4]))
    lines.append(END)
    block = "\n".join(lines)
    s = open(REGISTER_MD).read()
    if START in s:
        s = re.sub(re.escape(START) + ".*?" + re.escape(END), block, s, flags=re.S)
    else:
        i = s.index("| CR | Title |")
        s = s[:i] + block + "\n"
    open(REGISTER_MD, "w").write(s)


if __name__ == "__main__":
    print(build())
    write_register_md()
    print(REGISTER_MD)
