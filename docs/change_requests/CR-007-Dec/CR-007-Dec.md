# CR-007-Dec — Access management in all three modules

**Month: December 2026**

| | |
|---|---|
| **Commit** | `66b11cd` |
| **Kind** | C (backend and frontend). One new table, two columns |
| **Module** | PracticeLab batch, Auditor batch, Assessment sessions; coder, auditor and candidate screens |
| **Score impact** | None |
| **Decided by** | The user, 2026-12. No passphrase on these actions; the trainer's name is recorded instead |

## What a trainer gets, in all three modules

1. **Release a browser.** A session or paper is held by the browser that opened it. When a person's own browser changes, the trainer releases it; nothing they did is lost.
   - Assessment gains the one-device lock the other two modules already had. A paper is held on start, save and submit, and released with its answers and clock untouched.
   - PracticeLab and Auditor previously checked the browser only on open, so a second browser could still post the submit. They now check on save and submit too.
2. **Reissue a code.** A new code in the module's own format. The old code stops working, and the work stays on the session.
3. **Add someone late.**
   - **Auditor:** a late auditor joins the CURRENT cycle. Their chart-use count excludes that cycle, so rotation does not hand them the next version.
   - **Assessment:** a late candidate's paper is drawn from the questions already on that assessment's papers, so a correction already applied (CR-005-Dec) comes with it.
4. **Access activity.** Every action writes a `session_events` row, and each batch screen lists them. The list is paged and scrolls inside its own height.
5. **At scale:** code lists search past a dozen names and scroll inside their own height.

Code generation when a batch is created is unchanged, at the user's request.

## Rules for a rebuilt backend

- **Who may submit:** a second browser on a held session gets 409; only a trainer release frees it. A claim older than the stale window can be taken over.
- **One log:** every release, reissue and add writes one `session_events` row. It is the only activity log.
- **No passphrase** on release, reissue or add. Record `released_by`, `reissued_by` or `added_by` instead.

## Verified

- Device lock, release, reissue and late people:
  - `test_assessment_device_lock.py`
  - `test_auditor_device_release.py`
  - `test_session_reissue.py`
  - `test_late_people.py`
  - `test_session_device_claim.py`
- Full suite green at this commit.

## IT action

- **Same Python backend:** `git am code.patch` and deploy.
  - The table and columns are created at startup.
  - Check the logs for `Migration DDL failed`.
- **Rebuilt backend:**
  1. Create `session_events` (columns as `backend/models/access.py`).
  2. Add `assessment_sessions.active_device VARCHAR(64)` and `last_seen_at TIMESTAMPTZ`.
  3. Implement the routes and fields in `openapi.diff.txt`.
  4. Then `git apply frontend.patch`. **Backend first:** the frontend sends `device` and calls the new routes.
- **Smoke:** `python3 scripts/smoke_deployed.py --base <your API>`, check the three "CR-007-Dec access activity" lines. A 500 there means `session_events` is missing.
