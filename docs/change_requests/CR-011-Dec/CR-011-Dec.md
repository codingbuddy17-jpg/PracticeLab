# CR-011-Dec — Batch TNI bands every topic, tagging limited data

**Month: December 2026**

| | |
|---|---|
| **Commit** | `273ece2` |
| **Kind** | C (backend and frontend). No schema change |
| **Module** | Assessment analytics: batch TNI on screen, batch PDF, TNI workbook |
| **Score impact** | None. Display only |
| **Order** | After CR-009-Dec (it changes the TNI built there). Backend first |
| **Decided by** | The user, 2026-12: "Always band it, tag it" |
| **Supersedes** | CR-009-Dec's evidence rule ("not enough evidence") |

## Why

On a small batch, many topics have fewer than 5 answers. CR-009-Dec put those in a "Not enough evidence yet" bucket with no band, which looked bad in the app and in the PDFs. The evidence count is batch-only: answers from this batch's submitted papers.

## What changed

1. **Every answered topic gets a band.** Red, Amber or Green from this batch's answers, on the same 85 / 75 bands.
2. **Thin evidence is a tag, not a band.**
   - Applies to a topic under 5 answers or 2 questions.
   - It carries a grey **"Limited data · N answers, M questions"** tag.
3. **Its action is "Re-check on the next paper".**
   - Never a whole-group session or named 1:1 coaching: a handful of answers is not grounds for calling people out.
   - Its insight says the same and names the question missed.
   - It offers no type or difficulty split.
4. **Progress cells.**
   - A paper cell under 3 answers is coloured by its band and marked "limited · n=…".
   - No change or trend is measured from it.
5. **Sorting.** Within a band, topics with enough evidence come first.
6. **The "Not enough evidence" bucket is gone everywhere:**
   - Screen: summary chips, section and pill.
   - Batch PDF: stat box and line.
   - TNI workbook: band text. A new **Evidence** column says "Limited data".

## Verified

- `tests/test_assessment_tni.py`, 3 new and rewritten tests:
  - a thin topic is banded red and tagged limited, with the re-check action and no group or 1:1 wording;
  - enough evidence is never tagged;
  - a two-coder batch reads as limited in the grid, the PDF and the workbook, with no change measured.
- Full suite **2,986 passed**; contract and specialty checks pass; frontend builds; boot check 200.
- Checked on screen with a five-coder batch.

## IT action

- **Same Python backend:** `git am code.patch` and deploy.
- **Rebuilt backend:**
  1. Apply the response changes in `openapi.diff.txt` to the TNI build.
  2. Then `git apply frontend.patch`. **Backend first:** the screen reads `limited`.
- **Smoke:** `python3 scripts/smoke_deployed.py --base <your API>`, check "CR-011-Dec TNI tags limited data". It needs at least one assessment batch and skips otherwise.
