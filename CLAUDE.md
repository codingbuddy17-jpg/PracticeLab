# PracticeLab — working notes

A medical coding training platform. Trainers upload charts and answer keys;
coders practise against them and are graded; auditors review pre-coded charts
carrying deliberately introduced errors.

Four modules: **Chart Library**, **PracticeLab** (coder), **Assessment** (MCQ),
**Auditor**. See `docs/DATABASE_MIGRATION_RUNBOOK.md` and
`docs/DATA_STORAGE_MODEL.md` for the data side.

---

## Stack, and what not to add

| | |
|---|---|
| Frontend | React 18 · TypeScript · Vite |
| — libraries | `lucide-react` icons · `recharts` charts · `axios` · `react-router-dom` · `react-hot-toast` · `@tiptap` rich text |
| Backend | FastAPI · Python 3.11 (prod, `backend/runtime.txt`) · SQLAlchemy 2.0, **sync** |
| Database | PostgreSQL (Render). Tests and local dev use SQLite |
| Storage | S3-compatible (Cloudflare R2) for chart page images |
| Hosting | Render, `render.yaml`. **Auto-deploy is ON** — a push to `main` deploys |

**Do not introduce new dependencies, frameworks or patterns** without asking.
This codebase is being migrated to an internal environment by a team that did
not write it, and every added tool is something they must adopt. That includes
CSS libraries, state managers, ORMs and test frameworks.

The libraries above are already sanctioned — use them rather than hand-rolling.
Charts are `recharts`; there is no second charting approach.

**Styling is inline `style={{}}` objects only.** No CSS modules, no Tailwind,
no styled-components. Shared style objects live in a `styles.ts` per feature
folder; a new screen should spread an existing one rather than start over
(`const s = { ...pl, ...mine }`).

Local Python is 3.9 (`.venv/`), production is 3.11 — so the local environment
is the *stricter* one. Keep backend code 3.9-compatible (no `match`, no `X | Y`
in runtime positions); 3.10+ syntax would run on Render but breaks the local
test suite, which is where it gets caught.

---

## The four checks

Run all four before pushing anything non-trivial. The suite alone is not enough
— see the migration trap below for a bug that passed 2000+ tests and still took
production down.

**CI runs all of this on every push** (`.github/workflows/checks.yml`), so a
push no longer depends on anyone remembering. Two things live there that you
cannot get locally without a PostgreSQL: `scripts/check_pg_parity.py` on every
push, and the full suite against PostgreSQL nightly.

```bash
cd backend && PYTHONPATH="$PWD:$PWD/tests" ../.venv/bin/python -m pytest tests -q -p no:warnings
```

```bash
.venv/bin/python scripts/check_api_contracts.py
```

```bash
.venv/bin/python scripts/check_specialty_sync.py
```

```bash
cd frontend && npm run build
```

`check_api_contracts.py` asserts every path the frontend calls resolves to a
real backend route. It scans source statically, so a path built by
interpolation (`` `/x${q}` ``) is invisible to it — append query strings
**after** the template literal.

`check_specialty_sync.py` asserts the frontend specialty lists match the
backend `Specialty` enum. They are duplicated with no shared source of truth,
so adding an enum member silently leaves dropdowns stale.

**Two more, for the two things none of the above can see.**

`scripts/check_pg_parity.py` builds the schema on a real PostgreSQL and
inspects it. SQLite is more permissive in ways that have taken production down,
and those are properties of the built schema, so this finds them in seconds
without running a test. Ids with no default FAIL; prose in a bounded VARCHAR
warns.

`scripts/smoke_deployed.py --base https://chart-viewer-api-rxrd.onrender.com`
exercises the DEPLOYED app. Everything else checks local code, and the gap
between "the code is correct" and "the running service works" is where this
project has actually been hurt. **Use `--write`**: this codebase degrades to
silence, so reads pass against a database that cannot be written to — which is
exactly how a total E/M outage looked healthy from outside. A run that asks
for `--write` and cannot perform one now FAILS rather than skipping: the script
once asked for `/charts` (not a route), read the 404 as an empty environment,
skipped the write and printed PASS while nine E/M charts sat there. It is
stdlib-only, so `python3` runs it without the project's dependencies.

The API's host is `chart-viewer-api-rxrd.onrender.com`. The obvious name
without the suffix does not serve. The UI **is** at the obvious
`chart-viewer-ui.onrender.com`, so `CORS_ORIGINS` in `render.yaml` is correct —
only the API service name there lacks the `-rxrd` suffix Render assigned it.

**Boot check** — the only one that catches a total outage, and the one the test
suite cannot give you, because tests never start the app:

```bash
cd backend && DATABASE_URL=sqlite:////tmp/boot.db STORAGE_ENDPOINT_URL=x STORAGE_ACCESS_KEY=x STORAGE_SECRET_KEY=x STORAGE_BUCKET_NAME=x STORAGE_PUBLIC_URL=x MASTER_ADMIN_PASSPHRASE=x ../.venv/bin/python -c "import uvicorn,threading,time,urllib.request; from main import app; r=[x for x in app.routes if hasattr(x,'methods')]; s=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=8899,log_level='error')); threading.Thread(target=s.run,daemon=True).start(); [time.sleep(0.25) for _ in range(20) if not s.started]; print(urllib.request.urlopen('http://127.0.0.1:8899/openapi.json',timeout=5).status,len(r)); s.should_exit=True"
```

---

## Schema: there is no Alembic

`init_db()` runs on **every** boot:

```python
Base.metadata.create_all(bind=engine)   # ORM-defined tables
_run_migrations()                        # 21 raw CREATE TABLE + 92 ALTERs
report_schema_drift()                    # logs columns the models expect and the DB lacks
```

**`create_all()` creates missing TABLES. It never alters an existing one.**

This is the single most expensive trap in the codebase. Adding a column to an
existing model is invisible to `create_all()`, so:

- every test passes, because the test database is rebuilt from the models each run
- production breaks, because its table is old and has no such column

**A new column on an existing table needs an `_add_col()` call in
`database.py`.** A new table does not.

**A new raw-DDL table needs `_PK`, not `id INTEGER PRIMARY KEY`.** That exact
phrase is SQLite's auto-assigning rowid alias; in PostgreSQL it is a plain
integer with no default, so every insert omitting `id` raises
`NotNullViolation`. It bites only tables with **no ORM model** — for the others
`create_all()` builds them properly and the raw statement is a no-op behind
`IF NOT EXISTS`. It took the whole E/M module down: no answer key, grading
result or scoring config could be written, with 2,510 tests green.

**Migrations fail silently on PostgreSQL and pass on SQLite.** Four had never
run in production. Write dialect-portable SQL: `TRUE`/`FALSE` not `1`/`0` for
booleans, and `CAST(x AS TEXT)` rather than `::text`, which SQLite rejects. This took `/auditor/batches` down with
2074 tests green.

Migrations are additive and non-fatal — a failure logs and startup continues.
After any schema change, check deploy logs for `Migration DDL failed`.

**Counting tables:** `Base.metadata` reports 35, and that is wrong. Six tables
(`em_*`, `practice_*`) exist only in raw DDL and are invisible to the ORM. The
real schema is **46 tables / 645 columns**. Count by building it —
`init_db()` against a throwaway SQLite file, then `inspect(engine)`.

---

## Layout

```
backend/
  main.py  config.py  database.py  schemas.py
  models/     charts · practicelab · assessment · auditor
  routers/    *_pkg/ packages, one module per concern
  services/   grading, allocation, scoring, exports, mutation
  tests/
frontend/src/
  api/        one module per backend area
  pages/      practicelab/ · assessment/ · auditor/ · top-level screens
  components/ hooks/ types/ theme.ts
scripts/      the two contract checkers, and the CMS code-set ingest
docs/         IT handover documents
```

Shared logic belongs in `services/`. `draw_for_person` in
`services/allocation.py` is drawn on by both the coder and auditor allocators —
prefer extending a shared function over copying it.

### The handover documents are cascaded — regenerate, never retype

`docs/` holds the IT handover set. The role-based training guides went to the
IT team on 2026-10-15. The **access-control design has NOT been issued yet** —
corrected by the user on 2026-11-05 — so it can still be changed freely, and
should be made right before it goes rather than re-issued afterwards. For
anything already cascaded, a change is a re-issue to people holding a copy, so
keep the builders authoritative and rebuild:

| Document | Builder |
|---|---|
| `PracticeLab_User_Guide_Coder.docx` · `_Trainer.docx` · `_Complete.docx` | `_user_guides_build.js` |
| `PracticeLab_Access_Control_Design.docx` | `_auth_docx_build.js` |
| `PracticeLab_Role_Access_Grid.xlsx` | authentication/authorization companion to the design doc |
| `PracticeLab_Analytics_Guide.docx` | `_analytics_docx_build.js` |
| `PracticeLab_Feature_and_Workflow_Guide.docx` | `_guide_docx_build.js` |
| `PracticeLab_Database_Schema_Reference.docx` | `_schema_docx_build.js` |
| `PracticeLab_Container_Deployment.docx` | `_container_docx_build.js` |
| `PracticeLab_Chart_Composition_Taxonomy.xlsx` | `_chart_composition_xlsx_build.py` (openpyxl) |
| `PracticeLab_Chart_Inventory_Tracker.xlsx` | `_chart_inventory_xlsx_build.py` (openpyxl) |
| `PracticeLab_Chart_Pool_Tracker.xlsx` | `_chart_pool_xlsx_build.py` (openpyxl) |
| `PracticeLab_Change_Register.xlsx` + `change_requests/REGISTER.md` table | `_change_register_build.py` (openpyxl) |
| `PracticeLab_Role_Access_Checklist.xlsx` | `_role_checklist_xlsx_build.py` (openpyxl) |

Every builder dates the document **when it is built**, not from a hardcoded
string — a regenerated document carrying an old date is worse than an undated
one, because the reader cannot tell it was refreshed. Never hand-edit a
`.docx`: the next build silently discards the edit.

The role access checklist is the auth build spec for the IT team: 74 actions
across the four modules, each with the endpoint behind it, what the application
gates TODAY, and a tick per role (Coder/Auditor 8, Trainer/Supervisor 37,
Leader 56, Admin 68 of 74 — Admin is not 74 because nobody submits another
person's session). Roles are ordered supersets, not independent permission
sets. Every row was read off the `@router` decorators, so Gate TODAY is what
the code enforces rather than what anyone intended.

Three states per cell, not two: tick allowed, cross NOT allowed, blank NOT YET
DECIDED, each with its own live count row — a blank must never read as a
considered refusal. A hidden column holds the shipped proposal and a CHANGED
column flags every row the business moved, which is the list to walk IT
through. The sheet is protected without a password and only the tick cells are
unlocked, so a stray keystroke cannot break a formula.

**The passphrase is enforced three ways, and only one is greppable.** An
inline `if passphrase != MASTER_PASSPHRASE`, a helper call
`require_passphrase(payload.passphrase, "...")`, and a dependency
`_: None = Depends(require_passphrase)` — the third has no comparison line at
all, and five routes use it (the question bank, question edit, question status,
response override). A nested compare under `if chart.uploaded_by != actor` is
conditional on ownership, not absolute. Searching for the word reports 42
routes; **37 actually enforce it, 30 always and 7 conditionally**. Never
establish a gate by text search.

Conditional gates worth knowing: chart edit, retire, restore and add-files key
on ownership; both bulk key uploads gate only when `replace` is set; and
`upsert_answer_key_inline` gates only when a key already exists — so **the
first answer key written to a chart is ungated in both IP/OP and E/M**, while
changing one is gated.

It records **five gaps and asymmetries** — pairs where the app
gates one action and leaves its twin open, so one of the two is wrong today
whatever the role model becomes. Three are open. CR-013-Dec closed two:
deleting an assessment's sessions (passphrase, refused once anyone has started
— a status past pending/expired, a start time or a saved answer — and logged),
and editing an E/M key (passphrase to change an existing key, as IP/OP, and the
edit now re-grades scored work — `regrade_chart_everywhere` returned early for
E/M before, so old results kept the old key's scores). The worst still open:
`GET /auditor/batches/{id}/plantings` is ungated, which does not merely leak
answers but voids the restraint measurement the auditor module exists to
produce; and `GET /practicelab/answer-key/{id}/detail` reads per-chart keys
ungated while the bulk export is gated, which protects nothing. Fix those
regardless of roles. Neither bulk key upload (IP/OP or E/M) re-grades on
replace; only the one-chart edit does.

Two earlier claims were WITHDRAWN on checking the code: allocation and batch
close are ungated in BOTH PracticeLab and Auditor, so neither was an asymmetry.
Replacing a chart's page files IS stricter than adding them, deliberately, with
a comment saying it destroys the only copy — design, not defect. 52 of the 74
rows are now cross-checked against the routers mechanically, and the builder
reports any mismatch.

**`category` is free text, and the app never parses it.** Upload stores the
string verbatim (`meta["category"].strip()`); the allocator splits the
TRAINER's filter on commas and substring-matches each piece
(`Chart.category.ilike("%piece%")`, OR'd). So a chart filed as `Sepsis, Renal`
is found by a filter of either, and several topics per chart WORK for
assignment. What breaks is counting: `group_by(Chart.category)` treats the whole
string as one value, so `Sepsis, Renal` is a third value beside each of them.
`/charts/categories` derives the dropdown from that same group_by, so the
vocabulary is whatever anyone typed — and `/charts/categories` is not called by
any screen. Nothing in the app is a dropdown: upload, batch allocation and
chart search are all free-text boxes.

`SHORT_NAME` in `_chart_taxonomy_data.py` is the vocabulary the app lacks: one
short name per topic, at most 25 characters, what a trainer actually types.
Because matching is substring, the module asserts **no short name is a
substring of another in the same specialty** — otherwise one topic's count
silently includes another's. That is why IPD-06 reads `Respiratory medical` and
IPD-19 `Thoracic surgical` rather than `Respiratory` and `Respiratory
surgical`. Five guards cover it (missing, extra, duplicate, comma, length) and
all five were proved to fire.

Difficulty has two vocabularies for one concept: the app enum is
`Beginner/Intermediate/Advanced`, the HC framework and the taxonomy say
`Basic/Moderate/Complex`. The app's words win in anything a trainer types; the
mapping is on the pool tracker's Field Conventions sheet.

`_chart_taxonomy_data.py` holds the specialty pools, the 111 topics, the short
names and the build priority, and **all three** chart workbooks import it — the taxonomy, which
publishes the standard, and the inventory tracker, which records what the pool
actually holds. Importing it validates the weights, so a builder fails before
writing a cell rather than publishing totals that do not add up. Add a topic
there, never in a builder: that module exists because this codebase has been
bitten before by two copies of one list drifting apart.

The inventory tracker's register starts **empty** by design — a row exists once
a chart exists, and what is unsourced is computed against the plan rather than
held as placeholder rows. Its expected dates come from the HC build-hour rates
and an editable FTE per specialty, so a slipping date points at a rate or a
staffing assumption rather than at nobody in particular. Its formulas cover
register rows 5-1004 and issue rows 5-504; data past those rows is silently
uncounted, so extend the formulas rather than typing past them. openpyxl cannot
write native PivotTables, which is why every summary view there is formula-driven.

The pool tracker is the training team's working file: the live pool, topic and
specialty coverage, a 24-month upload trend, recent activity by window and by
trainer, and an assignment builder for selective practice. Its Chart Database
sheet's first nine columns are the live `charts` table in table order, so a
future export pastes in without reshaping. Audit versions live on their own sheet, one row per authored key set, because
a chart may hold several and they cannot sit on the chart row. The two sheets
feed each other: typing a chart number on the versions sheet pulls that
chart's specialty, primary topic, difficulty, alias, status and cycle count
across, so nothing about the chart is retyped and the two cannot disagree;
the version COUNT travels back the other way into the chart row, which is
what the dashboard reads. A row still cannot create itself — Excel has no
way to add one when a chart is entered — so typing the chart number is the
single manual step and everything else follows from it. The tracker
reproduces the allocator's arithmetic rather than guessing at it: rotation is
`pool[uses mod version count]`, so the next version a cycle will serve is
computable, and the sheet marks that row NEXT. It also flags the two tells the
module is vulnerable to — a chart with ONE active version shows every auditor
the same planting, and `always_plant` used widely means a chart never comes up
clean. Zero planted findings is legitimate (a curated clean chart with an
authored query determination), so it reads blue rather than red.

The 111 topics are not a closed list. The Category Dictionary carries 20 spare
rows where the team registers a provisional topic (specialty and short name
typed, target optional), and a chart whose category matches no dictionary row
is reported on the dashboard as off-list rather than vanishing: it counts as a
chart but toward no topic's coverage, which the Recognised column exposes by
comparing dictionary matches against the comma count. A topic that turns out to
be permanent belongs in the taxonomy module properly, which means taking its
share from a sibling so the weights still sum to the HC parent. A live Name
check column flags a short name that contains or sits inside another in the
same specialty, and flags BOTH sides, because substring matching makes both
counts wrong.

Two sheets count two different
things on purpose — Specialty Overview counts CHARTS, the Category Dictionary
counts TOPIC COVERAGE, and the second total is larger because a multi-topic
chart counts under each topic it carries. Kept a separate file from the
inventory tracker at the user's choice, because the two answer to different
audiences on different cadences.

The chart composition taxonomy is the topic layer beneath the Coverage Matrix
in `PracticeLab_HC.xlsx` (that workbook is the authority for baseline pools,
difficulty tiers, sourcing channels C1-C8, exclusions X1-X7 and the required
tags). Topic weights decompose an HC parent percentage and must sum back to it
exactly; the builder asserts this before writing a single cell, and each
category band row carries the same check as a live formula. Seven specialties
are covered, priority runs P1 to P4, and its Decisions sheet records what is settled as well as what is
open. Denials/Edits and Ancillary are deferred, and ED Profee (400),
Surgery (300) and ED Single Path (300) carry pools set outside the HC model, so
that model's build hours and team size understate by 1,000 charts until they
are added to it.

Coder and trainer guides are split deliberately. The coder guide must not
describe a trainer screen: it tells a coder what the people grading them can
see, which is the one thing the split exists to prevent.


### Changes for the migrated app go through a change request

The IT team's deployment kept this React frontend and restored the PostgreSQL
dump. The user believes they **reimplemented the backend in .NET** but has NOT
confirmed it (2026-11-19) — so every CR serves both routes: `code.patch` (the
complete committed change, `git am` onto the same Python app) and the spec plus
`frontend.patch` for a rebuilt backend. Generate `code.patch` from the CR's
commits restricted to backend/frontend/scripts, and prove the set applies in
order to the pre-CR-001 code and reproduces the current tree.
**Agreed but ON HOLD: one branch and pull request per change.** The user
said on 2026-11-19 "don't create any branch for now, just put it in your
memory" — so until they say otherwise, keep working on the session branch and
pushing to `main` as before, and create no `harish/...` branch or PR. When it
is switched on, the shape is below. The **numbering** applies regardless:
changes are numbered **by month, restarting each month**, in the
user's format `CR-NNN-Mon` (`CR-010-Nov`; December starts at `CR-001-Dec`).
CR-001 to CR-009 are November 2026's first nine. The ID carries no year, so
the year goes on the PR description's first line ("Month: November 2026") and
in the register's Month column. PR title: `CR-010-Nov - Short title`. Branch:
`harish/cr-010-nov-short-title` (lowercase, no spaces). Merge only when the
user says to deploy. The PR link is what goes to IT — it stays valid after the
merge and shows only that change — and it is recorded on the CR's register
row. CR-001 to CR-009 went straight to `main` and have no PR; the compare link
`9f232cb...7220be1` covers them.
Every change to this app gets a folder in `docs/change_requests/` and a row in
its `REGISTER.md`: the spec (`CR-NNN.md`), `frontend.patch` (applies as-is),
`openapi.diff.txt` (generated), and a `smoke_deployed.py` check IT can point at
their own API. One logical change per commit, so a patch carries nothing else.
**Every change is also logged in `docs/_change_register_build.py`** (user,
2026-11-19): one CR entry plus one row per file-level change — file, function
or route, before, after, IT action, score impact. Rebuild it; it writes both
the Excel register and the REGISTER.md table, so the two cannot drift. A
change that moves scores gets its own CR, separate from display work.

Two things learned on CR-001. **The OpenAPI diff cannot see response-shape
changes** on routes that return plain dicts, which is most of them, so a new
field must be specified by hand in the CR. And **a Kind C change is ordered**:
the frontend is shared, so a patch calling new backend behaviour breaks their
deployment until that behaviour exists. Backend first.

**The post-submit review is built once, server-side.**
`services/practice_review.build_review` produces the classified side-by-side
(every line, right and wrong) that the trainer Review modal, the coder results
screen and the Excel export all render; `_build_coder_results` attaches it as
`review`. It describes grading and never re-scores, so its comparison rules
must track the grader's: E/M diagnoses are ONE order-blind set, so they are one
`Diagnoses` section carrying the one score — the primary is a row, and a
primary coded second is `correct` with a note (a separate Primary section put
the Dx points beside an "order" badge and read as a deduction never made); and MDM tables credit only elements the key ticked, so an
extra tick shows as `extra`, "Not penalised". A new MDM element needs a label in
`ELEMENT_LABELS`; a test fails per missing field.

---

**An assessment question is corrected once, for the whole paper.**
`services/assessment_rekey.change_question` re-keys (by option TEXT — order is
shuffled per coder) or voids a question on every frozen paper of one
assessment and re-grades what was submitted; a coder still sitting is graded
on the new key at submit. A voided answer has `assessment_responses.voided`
set, and `answered()` returns False for it, which is how every accuracy figure
drops it at once — a new reader must go through `answered()`. A trainer's
per-answer override still wins over a re-key. `services/assessment_question_summary`
is the one source for "who got this question right or wrong", used by the
drill-down and the responses export.

**The assessment TNI is built once, server-side.** `services/assessment_tni.build_tni`
feeds the batch drill-down, the batch PDF and the batch TNI workbook
(`/assessment/analytics/batch-tni.xlsx`), so the three cannot disagree. Rules
(user, 2026-12): topic RAG 85 / 75 (`GREEN_AT`/`AMBER_AT`, mirrored as
`TOPIC_GREEN`/`TOPIC_AMBER` in the analytics helpers — every topic colour uses
them, never a paper's pass mark); every answered topic is banded from THIS
batch's answers, and one under 5 answers or 2 questions is tagged `limited`
("Limited data · N answers, M questions") with the action "Re-check on the
next paper", never a group session or named 1:1s — a small batch must still
read as a TNI rather than a page of "not enough evidence" (user, 2026-12);
a limited progress cell is coloured but measures no change; topic spellings merge
on case and spacing (`topic_key`/`canonical_topics`, applied in every topic
reader); a topic whose answers rest mostly on flagged questions (Question
Signals' rules plus "strong coders miss it") says check the questions FIRST and
offers no type/difficulty split, because that split would be measured off the
suspect question. It uses only existing fields — no new question layers, at the
user's request. The per-coder action list is trainer only; nothing from it is
sent to a coder. Insight sentences must state the count they rest on.

**Assessment analytics filter by specialty on ANSWERS, never on a paper's
score** (user, 2026-12). A paper carries a specialty mix, so `AFilters.specialty`
keeps only sessions whose own paper carried it (`sessions_carrying`) and only
its answers (`f.keeps(spec)`) in every accuracy. Pass rate, average score and
a coder's paper score are whole-paper figures: under a specialty the server
returns them as None and the screens, the batch PDF and the matrix export
hide them, putting that specialty's accuracy (topic bands) in their place.
By Specialty is never narrowed by its own filter — it marks the pick. The
Batches tab takes the specialty alone (list, drill, TNI via
`build_tni(specialty=)`, batch PDF, TNI workbook); Coder History, the
single-paper drill-down and the per-coder PDFs/ZIP stay whole-paper. A new
analytics endpoint taking `AFilters` must apply `f.keeps` to its answers;
`tests/test_assessment_specialty_filter.py` holds each reader to it.

## Reference code sets are loaded by hand

`scripts/ingest_code_sets.py --write` loads ICD-10-CM, ICD-10-PCS, HCPCS
Level II and the MS-DRG CC/MCC list — about 186,000 rows. **Nothing calls it**,
deliberately: it downloads several megabytes, and hanging that off `init_db()`
would make every deploy slow and a CMS outage a failed startup.

Everything that reads it degrades to silence rather than erroring, so an
environment where it was never run looks like one where the features do not
exist. `GET /codes/status` says what is loaded. `--from-dir` reads files from
disk for environments with no route to cms.gov.

One consequence is not cosmetic: the auditor's PCS mutation draws its
replacement from the real tables. Without them, two-thirds of planted PCS
errors are strings that are not codes — which changes what auditors are scored
on, not just what they see.

Two CMS files are easy to take from the wrong place:

- **PCS descriptions come from the CODES file, not the tables file.** The
  tables say which codes exist, axis by axis; joining those seven titles gives
  a character-by-character breakdown rather than a procedure. Both are loaded —
  the axis titles are what name *which character* a planted error changed.
- **HCPCS descriptions wrap across several records** for one code, numbered in
  a sequence field. One record per code truncates them. The same file is the
  only source in the app that explains a **modifier**.

**CPT is absent and stays absent.** AMA copyright, licensed per user, and this
repository is public. CPT lines render bare and the answer-key checks decline
to judge five-digit numeric codes rather than pretend to have checked them.

Descriptions are wired where codes are **typed** (coder PDx/SDx/PCS, the
auditor's claim/revise/add rows, `AnswerKeyEditor`, `EMAnswerKeysView`,
`auditor/AuditKeys.tsx`) and, since CR-003, where they are **read and judged**:
the post-submit review and its export (server-side, `describe_review`), the
trainer's scoring notes, DRG Review, the CC/MCC key check, the trainer's
auditor review, and hover titles on most-missed codes. A description always
wraps or truncates inside its own column; a code matching on both sides of a
review row is described once. Still bare: the coder PDF beyond most-missed,
and anything CPT.

On a coder screen a description is a study aid; on a **key** screen it is a
check, and a wrong key is worse than a wrong answer because it silently grades
everyone against it. Key screens come first when extending this, not last.

---

**POA exempt codes come from CMS, never from a trainer.** The loader stamps
`code_descriptions.poa_exempt` from the FY POA exempt file (38,399 codes in
FY2027); NULL means not loaded and every reader then changes nothing.
`services/poa_exempt.py` is the one rule: an exempt code's POA is E on every
inpatient key (upload, editor, and a one-time correction when the list
loads), is never graded, and never receives a planted POA error. Screens use
`components/PoaSelect.tsx`, which sets E itself and re-checks every render —
several rows turning exempt at once lost all but one E when it ran on
dependency change only. In `--from-dir`, `POAexemptCodesFY27.txt` contains
"codes" and sorts first: the CM lookup excludes "poa" or it loads the exempt
list as the code set.

## Conventions that keep biting

**The master passphrase never goes in a URL.** It is the single shared
credential gating retire, delete, force-close and the question bank, and it is
currently passed as a query parameter in 13 places — query strings are written
to server, proxy and CDN logs, and `downloadAnswerKeyExport` puts it in a
`window.open` URL, which reaches browser history. Send it in a header or a body.

**Rates must ship their denominator.** A percentage whose base is unclear has
already caused one wrong-units bug. Label whether a figure averages or pools:
audit accuracy *averages* chart scores, component accuracy *pools* findings.

**An unmatched key code is not automatically "Missed".** The grader pairs it
with an unmatched coder code of the same family (ICD-10-CM category, PCS
section/body system/root operation, CPT first four) and reports Wrong_Code
with both codes (`grading_engine._report_unmatched`); the review uses the same
function. Before CR-007, Z77.9 for Z77.8 read "Missed Z77.8" and the coder's
code appeared nowhere — and Specificity Drops, which reads only Wrong_Code,
silently ignored every secondary diagnosis. Display only: scores come from
exact matches.

**`NA` is a real value and is not zero.** Nothing of that kind existed. Render
it as `NA`, never `0%`.

**Count in SQL, not Python.** Loading rows to `len()` them is fine at a dozen
and fatal at a thousand. Every list endpoint pages, and counts come from the
whole filtered set rather than the loaded page — counting loaded rows told a
trainer there were no closed batches whenever they fell past page one.

**No React hook below an early return.** `if (loading) return …` before a
`useMemo` means the first render runs fewer hooks than the next, which is React
error #310 and replaces the whole component with an error boundary. It cost two
live screens at once — the IP/OP answer key editor and the assessment Question
Signals tab, the latter taking two sibling tabs down with it. Neither the type
checker nor 2,600 tests noticed; only opening the screen did.
`tests/test_no_conditional_hooks.py` reads the source and fails on any of them.

**A recharts bar that never finishes its entry animation is never painted.**
Under v3 the geometry is computed and the bars simply do not appear: no error,
no warning, an empty plot with correct axes and a correct legend, which reads
as "everyone scored zero" rather than as a bug. It cost the auditor's Clean vs
Opportunity chart. `isAnimationActive={false}` is the fix. Nothing in the four
checks can see this — the build passes, the tests pass, the data is right — so
it is found only by looking at the chart. It was isolated by elimination
(hardcode the data, add a fill, remove the Cells, disable the animation), which
is the only way it will be found again.

**A session's life is the batch's life, and only the WRITE ends.** Practice
and audit tokens have no expiry column and never have, so the credential is
permanent. A clock is the obvious fix and the wrong one: tokens are handed out
days before the work, a batch runs for days rather than a sitting, and any
duration either fires mid-batch or is long enough to protect nothing. Closing
is already a deliberate trainer action meaning the work is done, so
`assert_batch_open` is the expiry. It gates submitting; reading a session and
its own feedback stays open afterwards, because a coder who cannot see how they
did has lost the point of the exercise and nothing is protected by hiding it
from them. The auditor module had this from the start; PracticeLab's four
checks were all trainer-side and the coder's own submit was ungated until
2026-08-24.

**Access management is the same in all three modules, and logged in one
place.** Release a browser, reissue a code, add someone late: each module has
the three routes, and every action writes a `session_events` row
(`services/session_events.record`), which each batch screen shows as its
access activity list. The one-device claim (`services/session_claim`) covers
open, save AND submit in all three — PracticeLab and Auditor once claimed only
on open, so a second browser could still post the submit. Reissue uses the
module's own token format through `services/session_tokens.unique_token`. Batch
code generation (PracticeLab tokens, auditor allocation, both assessment routes)
draws every code through `unique_tokens` — one uniqueness query per 500 — and
writes multi-row INSERTs; auditor allocation once drew codes with no check, so a
clash failed the whole run. `tests/test_code_generation_scale.py` holds 3 and 40
people to the same statement count. A late
auditor joins the CURRENT cycle (`late_auditors`), and its chart-use count must
exclude that cycle or rotation hands them the next version; a late assessment
candidate's paper is drawn from the questions already on that assessment's
papers, so a rekey or void already applied comes with it.

**The join link only LOOKS UP a code; it never makes or changes one** (user,
2026-12). Employee ID + a PIN said in the room shows a person their own
existing code (`services/join_link`, page `/join/{link}`, API `/joining/...`
— not `/join`, which the single-container SPA route would collide with).
A new link and PIN each time joining opens; 12 hours at most; no joining by
name. Every attempt is logged against its window (`window_id`), and a second
join for one employee ID from another browser is flagged. Codes handed out by
hand remain the fallback and must keep working whatever happens to the link.
The user decided (2026-12) that release, reissue, add-late and opening/closing
joining need NO passphrase; the trainer's name is recorded instead. The link is
built from the browser's own origin, so it follows whatever host serves the app.

**A coder or auditor sees their own results only when the batch allows it —
the user's standing rule (2026-12).** Two switches, the same for both roles:
results are released per batch — on submit (`show_results_to_coder` on the
access codes, `show_results_to_auditor`) or LATER by the trainer
(`results_released_at` on `batches` / `audit_batches` / `generated_assessments`,
CR-023/024-Dec; read only through `services/results_release` and
`services/assessment_release`) — and Accuracy (DPO) is shown to the person only
when the batch's `use_dpo` is on. A later release restarts nothing for scores
but moves the 3-day reopen window to start at the release; an Assessment
release shows wrong questions with the correct answer for 3 days, the score
for good. Withdraw clears both kinds in one statement. A person never gets a
FILE of the key against their work (CR-025-Dec): no coder or auditor export. Until released, nothing leaves the server — not
the summary, not a figure the screen merely hides. **Trainer views, analytics
and the reports a trainer reads always show DPO** wherever the specialty
computes it; the batch switch never hides it from them. DPO is always
computed (for auditors it is half the Audit Score), so a switch changes what
is shown, never what is scored. New person-facing figures go through
`_for_auditor` (auditor) or `_build_coder_results(for_trainer=False)` (coder).

**A guard must be per FIELD, not per file.** "Does this file mention
`CodeSuggest`" passes as soon as one branch has it — which is how the E/M
diagnosis rows and both key editors were reported as wired while rendering
plain inputs. Anchor a test on the value being described, then delete it and
watch the test fail. Same for screens: enumerate them, do not summarise.

**This is a desktop application.** The user confirmed on 2026-08-21 that it is
never used on a phone or tablet, so responsive layout is not a defect class
here — do not spend effort on breakpoints, and do not raise findings against
them.

**Copy earns its place or goes.** The batch screen carried five notices, most
narrating the next screen or the mode the trainer had just chosen. Keep what a
user cannot see for themselves; cut walkthroughs of screens that explain
themselves, and never name the internal engine doing the work.

**Build for the batch size, and close the loop before calling it done — the
user's standing rule (2026-12).** Batches run to hundreds of people. Before
finishing ANY build, check every place it touches that grows with people and
fix it in the same change, without being asked:
- screen lists of names: bounded height with their own scroll, a search past a
  dozen, pagination for tables — the page must never grow with the batch;
- Excel: no cell holding one-name-per-line (a row hundreds of lines tall) —
  join on one unwrapped line and give a one-row-per-person sheet for reading;
- writes touching every person: a fixed handful of statements, not one per
  person. psycopg2 sends an ORM/executemany UPDATE one ROW per round trip, so
  group identical values into one `update(...).where(id.in_(...))`, and guard
  it with a test counting statements by ROW (`len(params)` when executemany —
  counting calls hides it on SQLite). `tests/test_assessment_question_rekey.py`
  is the pattern;
- the connected paths: every reader of a changed field, every screen showing
  it, the server-side guard behind a hidden button, and what a coder can be
  sent (a new field on a frozen paper must join `take.py _TRAINER_ONLY_FIELDS`).
Then say what was found and fixed, rather than leaving it to be discovered.

**Check for siblings before calling a UI bug fixed.** These three classes have
each recurred more than once: unpaginated lists that die at scale, counts
computed over the current page instead of the query, and copy that describes
behaviour the code stopped having.

**Verify by measuring, not by reading.** Several real bugs here — unreachable
mutation branches, two successive version-selection faults, a quota that ate a
whole allocation — were found by running a probe and printing the distribution,
and were invisible to both inspection and the test suite.

---

## Domain rules that the code does not explain

**Specialties are not interchangeable.** Each grades different elements. `E/M`
is the outlier — graded on the 2023 AMA medical-decision-making table rather
than code matching, with its own tables and scoring path. `POA` (present on
admission) is mandatory on inpatient diagnoses and meaningless elsewhere.
**DRG-impacting is inpatient-only**; revenue-impacting is the wider notion and
covers principal diagnosis, CC/MCC secondaries, PCS, CPT, modifier and units.

**Never hardcode a specialty's form.** Sections and fields are served by the
API from `routers/auditor_pkg/shared.py`. A screen that assumes IP-DRG shape
breaks the other nine.

**E/M levels move along a ladder.** New-patient office, established office and
ED are three separate ladders; critical care (99291/99292) sits outside them
all. A level error is a near miss along one ladder — 99213 for 99214 — or the
same level on the wrong ladder, which is the new-versus-established mistake.
`services/em_levels.py` holds the ladders and the classifier; both modules
import it rather than restating the rules.

**The direction of a level error is the finding.** Upcoding is what payers
audit for and what coders are trained to avoid; downcoding is revenue quietly
left on the table with nobody watching. Same error count, opposite problems.

**99285 vs 99291 is the hardest question in the ED** — whether the condition
qualifies as critical care at all — and it is the one planting the generator
may not invent. An answer key says which code is right, not whether the call
was close, so it is planted only where a trainer has set
`AnswerKey.cc_boundary = "borderline"`. The 99292 unit count is NOT where
coders go wrong; it follows from the time, and critical-care **time** is not
planted at all — an auditor validates the code, not the arithmetic.

**Anything asking "does this chart have a key" must know about
`em_answer_keys`.** It has no ORM model and no row in `answer_keys`, so a join
against `AnswerKey` reports zero for every E/M chart — which told a trainer who
had just entered five keys that nothing could be graded. `EM_KEY_SPECIALTIES`
and `chart_ids_with_keys()` live in `services/em_audit_key.py`, because the
coder side and the auditor side both need them and neither should import the
other.

**OB and newborn are the IP-DRG priority, and they straddle the medical and
surgical split.** The user confirmed on 2026-10-15 that these are the areas
where errors are most often seen, so the chart inventory leads with them, then
GI, respiratory and cardiovascular. Vaginal delivery groups **medical** and
caesarean groups **surgical**, so OB cannot sit on one side of the HC Coverage
Matrix 55/45 split: filing all of it under surgical both misstates the parent
and hides half the sourcing need. The newborn record is a separate chart from
the maternal one, and its birth weight — entered in grams, where a hundred
grams moves the DRG — is the most consequential value on it.

**E/M is classified by service family, not by level.** The user set its
breakdown on 2026-10-15 and it spans annual wellness visits, transitional and
chronic care management, telehealth, minor office procedures billed with an
E/M, and neonatal per-diem critical care — none of which has an E/M level. So
the HC Coverage Matrix level split (35/40/25) and method split (80/20) are
checked ACROSS the E/M pool rather than decomposed, the same treatment Severity
gets on IP-DRG, and service family is the parent dimension. No HC percentage
changed; only its position in the hierarchy did.

Priorities: level 3 and 4 office visits and the inpatient/observation trio
(initial, subsequent, discharge) are **P1** — the widest spread of complexity
inside one code is what makes 99213/99214 the foundation. Level 5 office,
preventive and wellness, inpatient critical care and consultations are **P2**.
Levels 1-2, minor procedures with an E/M, TCM, telehealth and NICU/PICU are
**P3**. Chronic care management is **P4**, the only topic needing a fourth band.

Two production figures the pool deliberately does not mirror: level 5 runs
10-15% of production and holds 7% of the pool; levels 1-2 run 5-10% and hold
3%. A training pool weights the error-prone and high-dollar calls rather than
reproducing the production mix, and that divergence is intended, not drift.

**Critical care volume sits in the ED, not in E/M.** The user confirmed on
2026-10-15 that the numbers are far larger in ED Facility and ED Profee, so the
pools carry 270 critical-care charts in total and only 20 of them are E/M's:
`EDF-14` 56 and `EDP-08` 56 are the two largest topics of their kind, against
`EM-20` at 12 for the floor and ICU. ED Facility's 20% "Level 5 / critical
care" parent is fixed by the HC matrix, so the weight moved WITHIN it rather
than past it; ED Profee and ED Single Path parents are ours, so critical care
there went to 20% and 18%.

Each ED pool now carries its own boundary topic for the arguable cases —
`EDF-15` on the facility side, `EDP-07` on the professional — because a
generated error cannot invent the judgement about whether critical care was
delivered at all. Those charts earn their place by being argued, and only plant
where a trainer has set `AnswerKey.cc_boundary = "borderline"`.

Inpatient critical care (`EM-20`) and ED critical care (`EDP-08`) are different
topics in different pools and must never share a chart.

**`_chart_taxonomy_data.py` asserts that every topic id named in prose
exists.** Renumbering a specialty has twice left a scope note pointing at a
topic that had moved — which reads as authoritative and sends a sourcer to the
wrong place. The guard catches it at import, so both builders fail before
writing a cell. Prove a new guard works by breaking a reference on purpose and
watching it fire, the way the per-FIELD rule above demands.

**ED Facility, ED Profee, ED Single Path and E/M are four separate chart
populations.** The user confirmed on 2026-10-15 that the same clinical
encounter coded for the facility, coded professionally and coded single-path is
three different charts, and that none of them belongs in the E/M pool. So the
four chart pools add rather than overlap, sourcing is four distinct pulls
rather than one classified four ways, and an E/M inventory holding no ED
setting is correct rather than a gap. ED Facility grades facility acuity, ED
Profee grades professional MDM on the ED ladder, and ED Single Path grades both
on one record — where the two levels legitimately diverging is the finding, not
an error.

**E/M and ED Profee are auditable, and their key is a different table.**
`em_answer_keys`, adapted by `services/em_audit_key.py` into the ordinary key
shape. Never ask a trainer for an ordinary key as well: one chart with two
truths disagrees the first time either is edited, silently, with the coder
graded against one and the auditor against the other.

**E/M is not uniform, so its form is resolved per CHART.** A preventive visit,
a consult, or a visit levelled by time is not graded on medical decision making
at all, and `applicable_weights` drops the MDM weights for them. The auditor
form, its completion check, its submit gate and the trainer key screen all use
`sections_for_chart()`. Keying on category is safe — it is a property of the
encounter, already plain from the code on the claim — but never key on whether
something was planted. A chart with **no key** keeps the full form: absence is
not evidence it is preventive.

**MDM is audited as three levels, never as the 26 element ticks.** COPA, Data
Review and Risk — single-valued, Revise-only, picked from a list served by
`form_spec`. The ticks are what the coaching module grades; an auditor
disagrees with a judgement.

**MDM is an ordinary planted finding, not a slice of the score.** A fixed
weight has to be paid whether or not the chart has anything to pay it with, and
a separately scored *detection* component would pay for flagging — which the
module refuses everywhere else. MDM reports its own percentage in
`review_attributes` beside POA and Modifier, outside the code-line denominator,
split COPA/Data/Risk. If E/M volume ever demands more, add a distinct **E/M
Reasoning Score** beside the Audit Score; do not carve one out of it.

**Planting reads the declared E/M category, never infers it.** `em_levels.py`
knows three ladders plus critical care; preventive, consults and the rest are
off-ladder, so planting abstains — which fails safe per chart but makes
**category predict cleanliness across a batch**. An auditor who learns
"preventive means clean" stops reading them, and the render-identically rule
does not catch it.

### The chart viewer is the coders' only chart screen

Coding and audit screens do not show the chart: coders work dual-screen with
the Chart Library viewer (`components/ChartViewer.tsx`) on the other monitor.
Its text view is built by `components/chartDocument.ts → parseChart`, which
reads extracted page text as DOCUMENTS made of SECTIONS. A line is a heading
only when shaped like one (whole line a known name, known name + colon +
content, or ALL CAPS ending in a colon), never because it starts with a
section word. Extend the vocabulary there and re-measure on sample text —
the version before CR-004 found 3 of 17 sections and nothing noticed. Text
exists only for PDFs with a text layer; scans have none (OCR is backlog B-002).
Inside a flex-column scroll pane, children need `flexShrink: 0` or the browser
squeezes them and clips their text — only a screenshot showed that.

Coding aids (CR-009) are wording cues in seven categories, defined once in
`chartDocument.ts → AID_CATEGORIES` and matched by `findAids` (earliest start,
then longest, wins — so "complicated by" is linkage, not specificity). Never
draw a cue from an answer key. They are quiet on purpose — thin underlines, one
menu, four categories on by default — at the user's request ("not crowded, like
an encoder"); the one fill is uncertain wording in a final-diagnosis section on
an inpatient chart, because only there does the inpatient rule apply. Menu
counts come from the same strings the view highlights, or they drift.

### The Auditor module

**Charts must render identically whether or not they carry errors.** A clean
chart drawn differently — an empty section, a collapsed panel, a different
tint — tells the auditor the answer before they look, and destroys the
restraint measurement the module exists for. Colour by *category* is fine
because it is fixed per section; colour by *content* is not.

**Clean vs opportunity is trainer vocabulary.** The auditor's own screens and
results never name it.

**"Found" means found AND corrected.** Flagging alone earns nothing — an
auditor who marks every line wrong knows nothing. `detected_not_corrected` is
reported separately and never scored: "found 4, corrected 2" and "found 2 of 4"
both come to 50% and are different coaching conversations.

**Hand-picked allocation takes only the clean count.** The authored/generated
split follows the charts the trainer picks, because a quota of three authored
cannot be met if one picked chart has a version. Guided is the mode where
numbers steer the draw. Hand-picked is also the only mode that may **pin a
specific key version per chart** (`manual_set_ids`); the other modes refuse it,
since a trainer who did not choose the charts cannot be choosing their
versions.

**`Quotas.manual = None` ≠ `0`.** `None` means "no opinion, so a chart with an
authored version uses it"; `0` means "pass authored versions over". Conflating
them silently discarded every trainer-authored error set in Automatic mode.

**Version rotation keys on the chart's own use count** — not the cycle number,
not the auditor. Keying on the auditor gives four auditors three different
versions in one sitting; keying on the cycle pins a chart to one version
forever when it does not appear every cycle.

**Reasoning errors report where they sat and whether they mattered.**
`by_mdm_field` splits COPA / Data Review / Risk; `by_mdm_level_impact` splits
"Moved E/M level" from "Reasoning only". Keep the second — the 2-of-3 rule
means one shifted element usually moves nothing, and without the split every
reasoning error reads as equally costly.

**Analytics says "Score", not "Accuracy"** — Audit Score, Clean Chart Score,
Procedure Score, Query Score. IP leads with Procedure Score rather than DRG
accuracy. The procedure element reads "Procedure" in every specialty and
report, PCS or CPT alike (user, 2026-12); only a view holding both names the
code set ("Procedure (PCS)") — `services/audit_export.procedure_label`.

---

## Where things stand (updated 2026-12-10)

**Shipped to `main`, in apply order:** CR-001-Dec to CR-025-Dec. IT is sent a
table of CR · Title · spec link · short commit link (`/commit/<7-char sha>`),
plus the order and, per step, backend-first, schema change and score impact.
The user wants exactly that format for every handover. CR-013-Dec deliberately
carries two changes at the user's request (2026-12-08) — the delete-sessions
fix and the E/M key re-grade — although the second moves scores; the spec says so.

**CR-014 to CR-020-Dec (2026-12-10), rules worth knowing:**
- **IP-DRG is one 100-point scale, DRG included** (`grading_engine.finalize_ip`).
  A section the key does not use gives its weight to the others, DRG
  included. An extra code costs `extra_code_points` (default 1), capped at
  `extra_code_cap` (default 2) per section. A flagged chart has NO total until
  a trainer decides the DRG (`drg_pending`), so it stays out of every average.
  A decision re-scores from the sections every time (`apply_drg_decision`);
  never add DRG onto a stored total. A POA-only PDx difference does not flag.
- **E/M grades the CODE, not the complexity word.** A right code with a wrong
  modifier keeps 70% (`MODIFIER_CREDIT`). Extras use the INPATIENT setting,
  one rule everywhere, and `_em_scoring_cfg` is the one config loader.
- **Stored scores move only through Re-score** (Scoring Config, IP and E/M
  tabs): Preview writes nothing; Apply needs the passphrase and is logged.
- **A coder passes on their AVERAGE score against the specialty's own mark**
  (`grading.coder_verdict`, `pass_mark`); every report uses it. An auditor
  pass rate counts each PERSON once.
- **Two DPO switches per batch:** `dpo_reports` (trainer reports, default on)
  and `use_dpo` (coders, only while reports are on). DPO is always computed.
- **E/M writes its code errors to `grading_feedback`** (`em_code_errors`), so
  every error table covers it. Old results get rows when the E/M Re-score runs.
- **A submitted PracticeLab/Auditor code opens for 3 days**, then 410
  (`services/session_view_window.py`); reissue does not restart it.
- **Reactivate** reopens an expired, NEVER-started assessment code: same ID
  and paper, 8 hours from the click, no passphrase, logged. A started paper is
  refused, so it cannot become a retake. Status `expired` answers 410 on the
  take routes (it used to fall through and 500).
- **Anyone holding a code can sit it as its owner** (raised 2026-12-10). Not
  built: the user is asking IT whether their SSO binds a session to the
  signed-in person. If it does, an employee-ID check or room PIN adds nothing;
  the test is Kate, signed in, opening John's code and being refused.
- **One partial-credit rule (CR-021-Dec):** a right code with a wrong POA,
  modifier, Dx pointers or units keeps `PARTIAL_CREDIT` (0.7,
  `grading_engine`) of that code's points, once per line — details never
  stack. E/M's `MODIFIER_CREDIT` is the same constant. DPO is unchanged.
- **OP family and ED Single Path score on the IP rules (CR-021-Dec):**
  `effective_weights` redistributes a section the key leaves out, extras cost
  the IP config's `extra_code_points`/`extra_code_cap` (copied in by
  `_grade_chart_for_sp`, one setting), totals round half-up and sections add
  up to them. An ED Single Path level the key leaves blank drops out and a
  level coded there costs nothing; Ancillary's CPT (weight 0) is not graded.
  Re-score for these is `rescore-op` (`OP_RESCORE_VALUES`; ED Profee re-scores
  on the E/M tab). Batch Excel headings use the batch specialty's weights.
- **E/M totals are whole numbers (CR-022-Dec):** `total_score` is INTEGER, so
  the E/M total is `_half_up` before storing AND before PASS/FAIL; a decimal
  stored there made Re-score find a difference forever.
- **Release results (CR-023/024-Dec):** one shared `components/ReleaseResults`
  in all three modules, in the submissions area, active once anyone has
  submitted, closed batches included. Optional: small batches get manual
  feedback. Rationale per question was deliberately left out.

**IT's environment (user, 2026-12-08):** IT built SSO and role-based access.
Unconfirmed whether the API checks the ROLE on each request or only that the
user is logged in (screens hidden by role). Only the first closes the open
gaps; the test is an auditor, signed in, pasting
`<API>/auditor/batches/<id>/plantings` into the browser and getting 403. If IT
confirms it, record gaps 1, 3 and 4 as closed by their access control rather
than building passphrase fixes. Python vs .NET backend is still unconfirmed.
The repository is public, so every route name and the scoring logic are
readable by anyone; raised with the user, not decided.

**Open, not started:**
- Gaps 1 (auditor plantings/review), 3 (per-chart key read) and 4 (assessment
  answer-key PDF), plus the ungated responses workbook and paper ZIP — waiting
  on IT's answer above.
- Bulk key upload with replace re-grades nothing, in IP/OP and E/M alike.
- Access-control design document: not issued; finish before it goes.
- ICD descriptions in Assessment (discussed, not built): recommended first
  step is a trainer-side check of codes in questions and keys against the
  loaded code set, plus a re-check when the yearly code set loads; then
  descriptions in the post-submit review only — never during a sitting.
- Cohort / programme layer (raised 2026-12-08, discussion stage): track a
  cohort end to end across PracticeLab and Assessment, week on week, with
  recurring activities and possibly separate question pools. Today a cohort is
  only a free-text `batch_name` on assessments and a batch name/tags in
  PracticeLab; nothing links them. User's answers (2026-12-08): mostly one
  specialty per cohort; a programme template may be needed; classify with the
  same 85/75 RAG as the TNI; recurring activities are for production floor
  staff, sometimes the same people as trainees; PracticeLab and Assessment
  only for now (Auditor rarely used — design so it can join later); employee
  ID can be compulsory. Proposed shape: groups of two kinds (time-bound
  cohort, ongoing floor team) keyed by employee ID; activities link to a group
  and a period; one question bank with collections ("also in main pool" at
  upload, promote later) rather than separate pools; recurring series with a
  due list and one-click generation, no scheduler. Auditor stays out for now
  (rare use; the Audit Score includes restraint, a different scale). Pool
  Summary today is read-only counts per specialty; question status changes
  one at a time in the Question Bank (passphrase). Proposed: a collection
  filter and main-pool / collection-only counts on Pool Summary, each count
  drilling into a pre-filtered Question Bank with a bulk action bar (main
  pool in/out, collection add/remove, activate/retire, specialty change) —
  one statement per action, audited. A specialty change on an
  already-answered question would reshuffle past analytics, so block it or
  copy-and-retire. Still open: several collections per question?, which
  specialty-change rule, whether tagging needs the passphrase, and whether
  charts get the same treatment.
- Backlog from earlier: topic trend over time, hiding chart numbers, the leave
  start window, the coding-aids record, OCR (B-002).

## Tests: three traps specific to this suite

**Seeded randomness makes tests pass by luck.** The allocator seeds on
`batch_id:cycle:auditor`, and `batch_id` shifts whenever earlier tests create
more batches. A test asserting an exact split can pass for months and fail the
day someone adds a test above it. Assert the invariant that holds for every
draw, or construct the case so the split is forced. Two tests here have already
been rewritten for this.

**The test database is rebuilt from the models each run**, so it always has
columns production lacks — see the `create_all()` trap above. It is also
SQLite, not PostgreSQL: `NOW()` in raw DDL silently fails there, which once
left four assessment tables not existing at all under test.

**SQLite is more permissive than production**, so a green suite means less than
it looks. Two faults passed 2258 tests and appeared on the first real load:

- **VARCHAR lengths are not enforced by SQLite.** `String(60)` accepted a
  98-character value locally and was rejected outright by PostgreSQL. Use
  `Text` for anything holding prose that CMS or a user writes; a bigger number
  only moves the day it happens. Widening an existing column needs an
  `ALTER ... TYPE TEXT` in `_run_migrations()` — varchar→text is metadata-only
  in PostgreSQL, so it is cheap even on a populated table.
- **psycopg2 `executemany` is one round trip per row**, which
  `bulk_insert_mappings` issues. Invisible against a local file; against the
  database in Oregon the first load sat sixteen minutes without writing a row.
  Use multi-row `table.insert().values(chunk)`. If a bulk write hangs, look for
  `idle in transaction` + `wait_event = ClientRead` in `pg_stat_activity` —
  that pairing means the server is waiting on the client, so the cost is round
  trips rather than the query.

Any bulk write or new column wants **one real run against PostgreSQL** before
it is called done. `TEST_DATABASE_URL=postgresql://... pytest tests` now does
exactly that — one throwaway schema per test, and migration failures RAISE
rather than being swallowed the way they are on SQLite. Measured at ~90s per
test against a remote database, so point it at a local PostgreSQL; CI runs it
nightly against a service container.

---

## Git

Another agent works in this repository. **Stage named paths**, never
`git add -A`.

The repo is **public**: no credentials, no deploy-hook URLs, no database dumps.
`.gitignore` blocks `*.tar.gz`, `*.dump`, `*.sql.gz` and `*.bak` for that
reason; overriding needs a deliberate `git add -f`.

A push to `main` deploys to production automatically.
