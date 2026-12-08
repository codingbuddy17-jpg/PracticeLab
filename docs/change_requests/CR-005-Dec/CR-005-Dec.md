# CR-005-Dec — Assessment question results, and correcting a question's key for the whole assessment

**Month: December 2026**

| | |
|---|---|
| **Commit** | `40920df` |
| **Kind** | C (backend and frontend). One column added |
| **Module** | Assessment drill-down, session review, responses export |
| **Score impact** | **Yes**, only when a trainer corrects or voids a question. Nothing changes on deploy |
| **Decided by** | The user, 2026-12 |

## What a trainer gets

1. **Who answered a question.** In the assessment drill-down, open a question to see:
   - who answered it right;
   - who answered it wrong, with the option each person chose;
   - who skipped it.
2. **Correct the key, or void the question, once for the whole assessment.**
   - **Re-key:** the right answer is matched by option TEXT, because every coder saw the options in a different order.
     - Every submitted paper is re-graded.
     - A coder still sitting the paper is graded on the new key when they submit.
   - **Void:** the answer is kept, but it counts for no one, right or wrong.
     - It leaves the score and every accuracy figure.
     - Un-voiding restores it exactly.
   - A trainer's per-answer override still wins over a re-key.
   - The change can also be applied to the question bank.
   - The trainer sees what moved: papers, scores, pass/fail, and answers now right or wrong.
3. **Responses export:**
   - New **Question Summary** and **Answers by Person** sheets, built from the same summary as the screen.
   - The pass/fail row colour now uses the paper's own pass mark. It was a fixed 80, so a coder could show green in the file and FAIL on screen.

## Rules for a rebuilt backend

- **Voided answers:** `assessment_responses.voided` marks a voided answer. Every accuracy reader must treat a voided answer as not answered (`answered()` in `services/assessment_scoring.py`).
- **Hidden from coders:** the coder-facing paper must never carry `rekey_history`, `voided` or `void_history` (`take.py _TRAINER_ONLY_FIELDS`).
- **Overrides:** an override on a voided answer is refused with 400.
- **One write per group:** re-grading writes one grouped UPDATE per distinct value, not one per person (`tests/test_assessment_question_rekey.py` counts statements).

## Verified

- `tests/test_assessment_question_rekey.py`:
  - re-key by text across shuffled papers;
  - void and un-void;
  - override precedence;
  - a coder mid-paper;
  - statement count at scale.
- Full suite green at this commit.

## IT action

- **Same Python backend:** `git am code.patch` and deploy. One column is added at startup; check the logs for `Migration DDL failed`.
- **Rebuilt backend:**
  1. Add the column: `ALTER TABLE assessment_responses ADD COLUMN voided BOOLEAN NOT NULL DEFAULT FALSE`.
  2. Implement the two routes and the response fields in `openapi.diff.txt`.
  3. Then `git apply frontend.patch`. **Backend first.**
- **Smoke:** `python3 scripts/smoke_deployed.py --base <your API>`, check "CR-005-Dec question summary route".
