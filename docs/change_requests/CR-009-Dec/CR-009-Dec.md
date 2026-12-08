# CR-009-Dec — Assessment batch TNI revamp, and the batch TNI workbook

**Month: December 2026**

| | |
|---|---|
| **Commit** | `ae97e6b` |
| **Kind** | C (backend and frontend). No schema change |
| **Module** | Assessment analytics (batch drill-down, By Topic, Coder History), batch PDF, coder PDF |
| **Score impact** | None. Display only. Topic colours move to the new bands |
| **Order** | After CR-005-Dec (it reads `voided`) |
| **Decided by** | The user, 2026-12: existing data only, no new question layers; RAG 85/75; evidence of 5 answers across 2 questions; action list trainer only |

## What changed

The batch Training Need Identification is built once, server-side (`services/assessment_tni.build_tni`). The batch drill-down, the batch PDF and the new workbook all read it, so the three cannot disagree.

1. **Bands.**
   - Topics are green at 85%+, amber at 75–85%, and red below 75%.
   - This applies everywhere a topic is coloured: drill-down, By Topic, Coder History, the matrix and both PDFs.
   - It is never a paper's pass mark.
2. **Evidence.**
   - A topic is judged only with 5+ answers across 2+ questions.
   - Below that it reads "not enough evidence", never red.
3. **One topic, one name.**
   - "Sepsis" and "sepsis " are one topic, in every topic reader.
4. **Why a topic is weak.**
   - The wrong options most chosen.
   - The questions most missed.
   - A split by question type and by difficulty.
   - **Exception:** a topic resting mostly on flagged questions says *check the questions first*, and offers no split.
     - Flagged means the Question Signals rules, plus "strong coders miss it".
     - The split is withheld because it would be measured off the suspect question.
5. **What to do.**
   - Each topic gets one action: whole group, 1:1 coaching (with the coders named), check the questions, or watch.
   - Matching Chart Library charts are listed for practice.
6. **Progress.**
   - Each topic across the batch's papers, in date order.
   - Each coder's first-paper versus latest-paper figure for their weak topics.
7. **Per-coder action list (trainer only).**
   - Up to three weakest topics per coder, with the questions they missed.
   - Nothing from it is sent to a coder.
8. **Batch TNI workbook.** `GET /assessment/analytics/batch-tni.xlsx` has six sheets:
   - Topics
   - Questions
   - Coder Actions
   - Coder Misses
   - Weak Coders by Topic
   - Progress

   Each sheet has one row per item. No cell lists one name per line, so a batch of hundreds stays readable.

Every insight sentence states the count it rests on.

## Verified

- `tests/test_assessment_tni.py`: 14 tests covering bands, evidence, merging, suspect questions, gap types, the action list, progress, the workbook and the PDF section.
- Full suite **2,969 passed**; contract and specialty checks pass; frontend builds; boot check 200.
- **Scale, 300 coders × 4 papers:**

  | Step | Time |
  |---|---|
  | TNI build | 1.9 s |
  | Drill-down | 3.5 s |
  | Workbook | 2.6 s |
  | PDF | 0.4 s |

## IT action

- **Same Python backend:** `git am code.patch` and deploy.
- **Rebuilt backend:**
  1. Implement `build_tni`'s output as described in `openapi.diff.txt`. Read `services/assessment_tni.py` for the rules; it is the specification.
  2. Implement the workbook route.
  3. Then `git apply frontend.patch`. **Backend first:** the drill-down screen reads `tni`.
- **Smoke:** `python3 scripts/smoke_deployed.py --base <your API>`, check "CR-009-Dec batch TNI workbook route".
