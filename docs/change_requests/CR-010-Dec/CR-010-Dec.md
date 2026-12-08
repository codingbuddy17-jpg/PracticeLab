# CR-010-Dec — Access codes for large batches, and the auditor code clash

**Month: December 2026**

| | |
|---|---|
| **Commit** | `22eb139` |
| **Kind** | A (backend only). No schema change, no frontend change |
| **Module** | PracticeLab batches, Auditor allocation, Assessment generate and create sessions |
| **Score impact** | None |
| **Order** | Independent. Apply first of CR-010 to CR-012-Dec |
| **Decided by** | The user, 2026-12: fix the auditor bug and the speed; no "Download codes" button |

## What changed

1. **Bug fixed: auditor allocation could fail outright.**
   - Auditor allocation drew each session code with no uniqueness check.
   - A single clash with any existing code failed the whole allocation on the unique index.
   - Codes are now checked against the table and redrawn on a clash.
2. **Faster code generation in all four places a batch's codes are issued:**
   - PracticeLab "Generate codes" (`POST /practicelab/practice-sessions/generate-tokens`)
   - Auditor allocation (`POST /auditor/batches/{batch_id}/run-allocation`)
   - Assessment generate (`POST /assessment/generate`)
   - Assessment create sessions (`POST /assessment/sessions/create`)

   Each cost about three database round trips per person, so a batch of about 1,000 timed out. Each now costs a fixed handful of statements whatever the batch size:
   - one uniqueness query per 500 codes (`services/session_tokens.unique_tokens`);
   - multi-row INSERTs in chunks of 200.
3. **Unchanged behaviour:**
   - Codes stay unique within the batch and against every existing code.
   - Regenerating PracticeLab codes still returns the existing codes (`reused: true`).
   - Request and response shapes are unchanged.

## Verified

- `tests/test_code_generation_scale.py`, 7 tests:
  - a forced auditor code clash;
  - no repeats within a batch;
  - 3 people and 40 people cost the same number of statements in every route, counted by row.
- Each guard was shown to fail against the old code.
- These tests also pass on PostgreSQL 16.
- Full suite **2,986 passed**; contract and specialty checks pass; boot check 200.

## IT action

- **Same Python backend:** `git am code.patch` and deploy.
- **Rebuilt backend:**
  - Draw a batch's codes in bulk and check them against the session table in one query per chunk.
  - Redraw any clash.
  - Insert the rows in multi-row statements.
  - The auditor allocation clash is a real defect whatever the backend.
- **Smoke:** there is no new route. Generate codes for a test batch of a few hundred people and confirm it completes in seconds and every code is distinct.
