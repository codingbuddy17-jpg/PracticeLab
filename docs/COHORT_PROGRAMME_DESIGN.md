# Cohort & Programme — Design for review

**Status:** Phase 0 draft for review — nothing is built.
**Scope:** PracticeLab and Assessment. The Auditor module is out of scope for now, but the design leaves room to add it later.
**Score impact:** none. Nothing in this sprint changes how anything is graded.

---

## 1. What this adds, in one paragraph

A cohort of trainees, or a team on the production floor, becomes a thing the app knows about. People belong to it by employee ID. Every practice batch and assessment can say which group it is for and which week or month it counts toward. From that, the app builds a person × period timeline banded on the same 85 / 75 RAG as the TNI. Questions get collections, so a week's paper or a monthly refresher can be drawn from its own set without leaving the main pool. A programme template sets out what each week should contain, and a recurring series gives the floor team a due list.

---

## 2. What the code does today

These findings come from reading the models and allocators, and they shape the design.

| Area | Today | Consequence for cohorts |
|---|---|---|
| Assessment grouping | `generated_assessments.batch_name`, free text, may be empty ("Ungrouped") | It is the only cohort notion in Assessment. A spelling difference splits a cohort. |
| PracticeLab grouping | `batches.name` and `batches.tags` (free text) | Nothing links a batch to an assessment. |
| Identity, Assessment | `assessment_sessions.employee_id`, **optional**. The TNI falls back to the name when it is missing. | Must become compulsory for anything linked to a group. |
| Identity, PracticeLab | `batch_coders.emp_id` is **optional**. `practice_sessions` has **no employee ID**, only `coder_name` per batch. | A person's practice history can only be reached through `batch_coders` (batch + name → emp_id). Same-named people in different batches are indistinguishable without it. |
| Chart repeats | `draw_for_person` avoids repeats **within one batch only**, keyed by coder name | A cohort given a new batch each week **can be handed charts they already coded last week**. This needs fixing for cohorts. |
| Question repeats | Paper generation favours the least-recently-used question across the **whole bank** (`last_used_at`) | There is no per-person memory. A floor coder sitting a monthly refresher can meet the same question again. |
| Question pool | One bank; each question has one specialty and an Active/Inactive status | Status is changed one at a time in the Question Bank behind the passphrase. Pool Summary is read-only counts. |
| Paper recipe | `assessment_configs` holds a saved specialty mix and difficulty mix | Already close to a "paper plan"; extend it rather than add a second one. |

---

## 3. Concepts

### 3.1 Group
Two kinds, sharing one table:

| | Cohort | Floor team |
|---|---|---|
| Lifetime | Start and end date | Open-ended |
| Typical use | New-hire training programme | Production staff refreshers |
| Specialty | Usually one (it can carry more) | Any |
| Period | Week (Week 1, Week 2 …) | Month (Dec 2026 …) |
| Ends with | An outcome, if decision D3 says so | Nothing |
| Programme | Optional template | None, but carries recurring series |

### 3.2 Member
A person in a group, **keyed by employee ID**, with the name kept for display. Each membership has a joined date and a left date. One employee can be in several groups over time: a trainee finishes a cohort and joins a floor team, and both records stay attached to the same ID. That is how "end to end" works without merging groups.

### 3.3 Activity link
A PracticeLab batch or an assessment can carry a **group** and a **period label**. The link is optional and changes nothing about how the activity runs: codes, the join link, grading and release switches stay exactly as they are.

### 3.4 Period
A label plus a date range, generated from the group: weeks counted from the cohort's start, or calendar months for a floor team. Activities are placed in a period by the trainer and are never inferred from dates. A make-up paper sat in week 4 for week 3 stays in week 3.

### 3.5 Collection
A named set of questions such as "Cardio Cohort — Week 3" or "Monthly Refresher — Coding Guidelines". Each question also has an **in main pool** flag. A question can be collection-only, main-pool-only, or both.

### 3.6 Programme template
A reusable plan: specialty, number of weeks, and for each week what is due. For example: practice — 10 charts, topics Sepsis/Renal, Intermediate; assessment — 25 questions from collection "Week 3" plus the main pool, mix 60/30/10. A cohort started from a template shows each week's plan with a **Create** button. Nothing is created automatically.

### 3.7 Recurring series
A floor team's repeating activity: "Monthly coding refresher, 20 questions, collection 'Refresher' + main pool, no repeats within 6 months". It shows on a **due list**, and **Create next** generates that occurrence. There is no background scheduler: nothing fires unattended, and IT has nothing new to run.

---

## 4. Tracking and classification

### 4.1 The timeline (per group)
One row per member, one column per period, and a cell for practice and a cell for assessment. Each cell shows the score, its RAG band and how many charts or questions it rests on. Above the grid sit the group average per period and the change from the previous period.

- **Practice figure:** the person's average chart score across that period's batches (averages chart scores, as stated in the label).
- **Assessment figure:** accuracy over answered questions (pooled, voided answers excluded through `answered()`).
- **Bands:** 85 / 75, the same constants as the TNI (`GREEN_AT`, `AMBER_AT`).
- **Limited data:** fewer than 5 answers or 2 questions on the assessment side, and fewer than 2 charts on the practice side. The cell is coloured but labelled "Limited data · N", and it **measures no change**, the same rule the TNI follows.
- **NA** where the person had nothing in that period. It is never shown as 0%.

### 4.2 Status (per member, at the latest period)
| Status | Rule (proposed; thresholds editable) |
|---|---|
| **On track** | Latest period green, or amber and rising |
| **Watch** | Amber and flat or falling, or one red after greens |
| **Needs support** | Red in the latest period |
| **At risk** | Red two periods running, or falling three periods running |
| **Limited data** | Latest period has too little evidence to say |

Practice and assessment each get a status. See decision D1 for whether they also combine.

### 4.3 Fair comparison
"Improved by 6%" is only meaningful if the papers were alike.
- **Paper plan:** an assessment linked to a cohort week records its topic and difficulty mix. Before plans exist, the timeline marks a change between differently-built papers "different paper mix" rather than calling it improvement.
- **Anchor questions (optional):** a few questions repeated across periods give a like-for-like measure. These are the one deliberate exception to exposure control (§5.3).

### 4.4 Views
- Group timeline (above).
- Person history: one employee across every group they have been in, in order.
- Group vs group: two cohorts of the same programme, aligned by week number (Phase 3).
- Saved views: a named filter set on any of the above (Phase 3).

### 4.5 Export
One workbook per group:
- a Summary sheet (group averages per period, the status counts);
- a **one-row-per-person-per-period** sheet;
- a person × period matrix.

No cell lists names one per line.

---

## 5. Question pool

### 5.1 One bank, collections
There are no separate pools: a separate pool is a second copy, and two copies drift apart. A question lives once and carries:
- `in_main_pool` (yes/no). At upload: **"Also add to main pool"**, ticked by default.
- membership of zero or more collections (see decision D6).

Paper generation draws from:
- the main pool (as today);
- a collection;
- a collection plus the main pool, with a ratio.

### 5.2 Pool Summary and bulk actions
**Pool Summary** stays counts-only, with no question text, and gains:
- a collection filter beside specialty;
- the main pool split into Active, Inactive and *Collection-only* (questions that could be promoted);
- one row per collection: size, how many are also in the main pool, and when it was last used;
- every count is a link to the Question Bank, pre-filtered to exactly those questions.

**Question Bank** gains tick boxes, "select all N matching" and a **bulk action bar**:

| Action | Gate (proposed) | Effect on papers already issued |
|---|---|---|
| Add to main pool / Remove from main pool | Passphrase | None: affects new papers only |
| Add to / remove from collection | Open (see decision D8) | None |
| Activate / Retire | Passphrase (as today) | None (retire never deletes) |
| Change specialty | Passphrase + rule D7 | See D7 |

Each action:
- shows "This will change N questions" before it runs;
- runs as **one statement** whatever N is;
- writes one audit entry with the count and the question IDs.

### 5.3 Exposure control
A new rule at paper generation: **don't give a person a question they have seen in the last N weeks**, where N is set per series or cohort and defaults to 26 weeks for floor teams.
- It is looked up from that employee ID's past papers in one query for the whole batch, not one query per person.
- If the pool can't cover it, the shortfall is filled from the least-recently-seen questions and **reported on the paper**, never silently.
- Anchor questions marked on the plan are exempt.

The same idea is needed for **charts**. Today repeats are avoided only within one batch, so a weekly cohort batch can re-serve last week's charts. The fix extends `draw_for_person`'s seen-counts to cover the person's other batches in the same group, keyed by employee ID. One shared function gets the change and both allocators benefit, as the working notes ask.

---

## 6. Data model (proposed)

All of it is additive: new tables and nullable columns. Nothing existing is renamed or removed.

| Table / column | Purpose | Kind |
|---|---|---|
| `cohort_groups` | id, name, kind (`cohort`/`floor_team`), specialty, start, end, period unit, programme_id, outcome, created_by | new table (ORM) |
| `cohort_members` | group_id, employee_id, name, joined_on, left_on, outcome | new table (ORM) |
| `batches.group_id`, `batches.period_label` | link a practice batch | `_add_col` |
| `generated_assessments.group_id`, `.period_label` | link an assessment | `_add_col` |
| `question_collections` | id, name, specialty, description, created_by | new table (ORM) |
| `question_collection_items` | collection_id, question_id | new table (ORM) |
| `assessment_questions.in_main_pool` | default TRUE, so every existing question stays in the pool | `_add_col` |
| `assessment_configs.plan` | topic mix and anchor questions (extends the existing recipe) | `_add_col` |
| `programme_templates`, `programme_weeks` | the template and its per-week plan | new tables (ORM) |
| `recurring_series` | group, activity kind, recipe, cadence, repeat window, last created | new table (ORM) |
| `saved_views` | name, owner, filters (JSON) | new table (ORM) |

Rules this table follows:
- Every new table has an ORM model, so `create_all()` builds it correctly on PostgreSQL, and `check_pg_parity.py` checks it.
- Prose columns are `Text`, not bounded VARCHAR.
- Every column added to an existing table goes through `_add_col` with portable SQL (`TRUE`, not `1`).

---

## 7. Screens

| Where | What |
|---|---|
| **Trainer home → Cohorts** (new) | Group list (paged, searchable), with kind, specialty, period, member count and status counts |
| Group page | Members (bounded scroll, search, add/remove, import from a batch), Timeline, Activities (linked batches and assessments per period), Plan (if templated), Due list (floor team) |
| Batch / assessment creation | Optional "For group / period" pickers. For a group, the people list prefills from members and employee ID is required. |
| Link existing activities | A suggestion list (name match on `batch_name` / batch name and tags). **Every link needs a trainer's confirmation; nothing links silently.** |
| Pool Summary, Question Bank | As in §5.2 |
| Programme templates | List, then a week-by-week editor |
| Coder screens | **No change.** A coder never sees their group status, a classification or a comparison: all of this is trainer-only. |

Scale: every list here is built for groups of hundreds. Grids are paged, counts are done in SQL rather than over the loaded page, member lists scroll within a bounded height, and nothing on the page grows with the group.

---

## 8. Access (feeds the access-control design, not yet issued)

New actions, each needing a row in the role checklist:
- create, edit and close a group;
- add and remove members;
- link an activity;
- create, edit and use templates;
- create, edit and run recurring series;
- bulk pool actions;
- view the timeline;
- export.

Proposed gates are in decision D5. Today the app's only server gate is the passphrase. Where IT's role check runs on the API, these become role rules instead.

---

## 9. Delivery

| Phase | CR | Content | Schema |
|---|---|---|---|
| 1 | CR-014 | Groups and members (employee ID), member import from an existing batch, IDs-missing report | 2 tables |
| 1 | CR-015 | Activity link (group + period) and confirmed linking of existing activities | 4 columns |
| 1 | CR-016 | Timeline, bands, status; chart exposure across a group's batches | none |
| 1 | CR-017 | Group export workbook | none |
| 2 | CR-018 | Collections, `in_main_pool`, upload option | 2 tables + 1 column |
| 2 | CR-019 | Pool Summary counts and Question Bank bulk actions | none |
| 2 | CR-020 | Paper plans, anchor questions, per-person question exposure | 1 column |
| 2 | CR-021 | Programme templates | 2 tables |
| 3 | CR-022 | Recurring series and due list | 1 table |
| 3 | CR-023 | Group vs group, person history, saved views | 1 table |

Per CR:
- build;
- tests, with each new guard proved by breaking it, and statement counts checked at 3 and 300 people;
- the four checks, the PostgreSQL schema check and the boot check;
- a browser walkthrough with screenshots;
- the CR package (spec, `code.patch`, `frontend.patch`, OpenAPI diff, smoke check, register row, role checklist rows);
- two commits.

Each phase ends with a demo and handover documents rebuilt once (trainer guide, feature guide, schema reference, role checklist). Nothing reaches `main` until the user says deploy. About 24 commits in all.

Phase 1 is useful on its own. Each later phase needs the earlier ones in place, and IT can pause between phases without anything breaking.

---

## 10. Decisions needed

My recommendation is marked ★. Write your choice in the last column, or leave it blank to accept the recommendation. D1–D5 unblock Phase 1; D6–D11 can wait until Phase 2 starts.

| # | Question | Options | Needed by | Your answer |
|---|---|---|---|---|
| D1 | Are practice and assessment classified separately, or combined into one status? | ★ Separate, plus an overall = the worse of the two · Separate only · One weighted blend | CR-016 |  |
| D2 | Period unit | ★ Week for cohorts, month for floor teams · Choose per group | CR-014 |  |
| D3 | Does a cohort end with an outcome? | ★ Yes: Completed / Extended / Exited per member, recorded by the trainer · No | CR-014 |  |
| D4 | Link existing batches and assessments to groups? | ★ Yes, suggested by name and confirmed by a trainer · No, new activities only | CR-015 |  |
| D5 | Who can create groups, templates and series? | ★ Any trainer creates; closing a group and bulk pool actions need the passphrase · Leader/Admin only | CR-014 |  |
| D6 | Collections per question | ★ Several (a question can be in "Week 3" and in "Refresher") · One | CR-018 |  |
| D7 | Change specialty on a question already answered | ★ Copy into the new specialty and retire the original · Block it · Allow it (past analytics reshuffle) | CR-019 |  |
| D8 | Does collection tagging need the passphrase? | ★ No (it doesn't change what anyone is examined on) · Yes | CR-019 |  |
| D9 | Do charts get collections too? | ★ Not now: chart topics plus cross-batch exposure cover it; revisit after Phase 2 · Yes (+1 CR) | Phase 2 |  |
| D10 | Default repeat window for questions and charts | ★ Cohort: whole programme; floor team: 26 weeks · Other | CR-016 / CR-020 |  |
| D11 | Status thresholds (§4.2) | ★ As proposed, editable later · Change now | CR-016 |  |

---

## 11. Risks

- **Missing employee IDs on old data.** Existing PracticeLab coders often have none. CR-014 reports them rather than refusing old data. Linking an old activity whose people lack IDs links the activity, but its people show "ID missing" until a trainer matches them.
- **Wrong suggestions when linking existing data.** Name matching will propose wrong links sometimes, which is why every link needs confirmation.
- **Uneven papers read as progress.** Handled by paper plans and the "different paper mix" label, until plans exist.
- **The timeline becomes a ranking.** It stays trainer-only. No coder screen, coder PDF or release switch shows it.
- **Cross-batch chart exposure changes who gets which chart.** It does not change scoring. It is still announced in the CR because a trainer will notice different charts being drawn.
