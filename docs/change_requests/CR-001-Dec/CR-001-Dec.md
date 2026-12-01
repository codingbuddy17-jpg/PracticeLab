# CR-001-Dec — Stop every deploy switching DPO off on IP-DRG and ED batches

**Month: December 2026**

| | |
|---|---|
| **Commit** | `f80ad5c` |
| **Kind** | B (backend only). No schema change |
| **Module** | PracticeLab batch scoring (Accuracy (DPO)) |
| **Score impact** | None to any score. Restores a batch setting that deploys were wiping |
| **Urgency** | Deploy first, on its own: every deploy repeats the damage |

## Problem

`init_db()` runs on every boot. One statement clears `batches.use_dpo` on specialties that cannot carry DPO. It compared the column against enum **values** (`'IP-DRG'`, `'ED Facility'`, `'ED Single Path'`), but SQLAlchemy stores the enum **name** (`'IP_DRG'`, `'ED_FACILITY'`, `'ED_SINGLE_PATH'`). Only SDS, Surgery and Ancillary spell the same both ways. So every boot (that is, every deploy) switched DPO **off** on every IP-DRG, ED Facility and ED Single Path batch.

On the live app on 2026-12-01, all 5 IP-DRG batches and the 1 ED Facility batch showed DPO off. It cannot be told which of them a trainer had switched on.

## Rule

The clean-up's list carries both spellings: `IP-DRG`/`IP_DRG`, `ED Facility`/`ED_FACILITY`, `SDS`, `Surgery`/`SURGERY`, `Ancillary`/`ANCILLARY`, `ED Single Path`/`ED_SINGLE_PATH`. It now clears only specialties outside the DPO set (Edits, Denials, E/M, ED Profee), as intended.

A rebuilt backend should compare against however it stores the specialty, or better, run no such clean-up at boot at all.

## Verified

`tests/test_boot_keeps_dpo.py` creates a DPO-enabled batch of every specialty, boots twice, and asserts each keeps DPO exactly when its specialty supports it. It fails on the old statement (IP-DRG loses DPO) and passes on the fix.

## IT action

- **Same Python backend:** `git am code.patch` and deploy.
- **Rebuilt backend:** check your equivalent start-up step.

**After deploying, in either case:** a trainer re-enables DPO on any IP-DRG, ED Facility or ED Single Path batch that should have it, using the batch's Results page "Show Accuracy (DPO)" control.
