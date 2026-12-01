# CR-004-Dec — Trainers always see Accuracy (DPO); the batch switch governs only the coder

**Month: December 2026**

| | |
|---|---|
| **Commit** | `aca3f54` |
| **Kind** | C (backend and frontend). No schema change |
| **Module** | PracticeLab batch results, trainer review window, analytics, coder PDF |
| **Score impact** | None. Display only |
| **Decided by** | The user, 2026-12-01, as a standing rule |

## Rule (both modules)

A coder or auditor sees their own results only when the trainer has released them, and their Accuracy (DPO) only when the batch's DPO switch is on. **Trainer views, analytics and the reports a trainer reads always show DPO** wherever the specialty computes it. DPO is always computed, so a switch changes what is shown, never what is scored.

The auditor side already worked this way (CR-003-Dec). This CR fixes the PracticeLab trainer side. There, the batch switch also hid DPO from:
- the trainer's batch results
- the trainer's review window
- analytics
- the coder PDF

## Changes

1. **Batch results** (`GET /practicelab/batches/{id}/results`):
   - DPO figures are always filled where the specialty computes them.
   - `use_dpo` keeps its meaning (the switch).
   - New: `dpo_shown` and `dpo_to_coders`.
2. **Trainer review window:** `charts[].dpo` is present whenever computed (`_build_coder_results(for_trainer=True)`).
3. **Analytics coder summary and coder PDF:** cumulative DPO counts every DPO-capable batch, whatever its switch.
4. **Screens:**
   - The results page banner becomes the coder-visibility control ("Show to coders" / "Hide from coders").
   - The create-batch DPO checkbox now explains that trainers always see it.
5. **Coder-facing routes:** unchanged.

## Verified

- Full suite **2,914 passed**; contract and specialty checks pass; frontend builds.
- `test_dpo_visibility.py`: the trainer sees the figures with the switch off.
- `test_specialty_flow.py`: the coder does not see DPO while the trainer does.

## IT action

- **Same Python backend:** `git am code.patch` and deploy.
- **Rebuilt backend:**
  1. Return trainer DPO regardless of the switch, keep `use_dpo` as the switch, and add the two fields.
  2. Then `git apply frontend.patch`. Backend first.
