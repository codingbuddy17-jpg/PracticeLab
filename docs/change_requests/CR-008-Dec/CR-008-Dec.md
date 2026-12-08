# CR-008-Dec — Join link with Employee ID and PIN

**Month: December 2026**

| | |
|---|---|
| **Commit** | `f35d8eb` |
| **Kind** | C (backend and frontend). One new table, one new page route |
| **Module** | PracticeLab batch, Auditor batch, Assessment sessions; new public page `/join/{link}` |
| **Score impact** | None |
| **Order** | After CR-007-Dec (it writes to `session_events`) |
| **Decided by** | The user, 2026-12. No passphrase to open or close joining; the link follows whatever host serves the app |

## What it does

**Trainer side:**
1. The trainer opens joining on a batch.
2. They get a link and a PIN to say in the room.
3. The panel shows how many have joined and any flagged attempts. The trainer closes it when done.

**Person side:**
1. The person opens the link on their own machine.
2. They enter their Employee ID and the PIN.
3. They are shown **their own existing access code**.

**The link only looks a code up.** It never creates, changes or reissues one. Codes handed out by hand keep working whatever happens to the link.

- **Fresh every time:** each opening gets a NEW link and PIN, so closing and reopening kills every copy of the old link.
- **Time limit:** open until closed, or 12 hours, whichever is first.
- **No joining by name.**
- **Logged:** every attempt is recorded against its window (`session_events.window_id`) and shows in the batch's access activity (CR-007-Dec). A second join for one Employee ID from another browser is flagged.
- **Host:** the link is built from the browser's own origin, e.g. `https://<your app host>/join/AB12CD34`.

## Two paths, deliberately different

| Path | Serves |
|---|---|
| `/join/{link}` | the page, from the SPA |
| `/joining/...` | the API |

The API cannot use `/join`, because in a single-container deployment it would collide with the page.

## Verified

- `tests/test_join_link.py`:
  - lookup by Employee ID and PIN;
  - wrong PIN;
  - closed and expired windows;
  - a new link on reopen;
  - a second browser flagged;
  - nothing created or changed.
- Full suite green at this commit.

## IT action

- **Same Python backend:** `git am code.patch` and deploy. `join_windows` is created at startup.
- **Rebuilt backend:**
  1. Create `join_windows` (columns as `backend/models/access.py`).
  2. Implement the `/joining` routes in `openapi.diff.txt`.
  3. Then `git apply frontend.patch`. **Backend first.**
- **Web server:** route `/join/*` to `index.html`, like every other SPA page. Without it, the link opens a 404.
- **Smoke:** `python3 scripts/smoke_deployed.py --base <your API>`, check the two "CR-008-Dec" lines.
