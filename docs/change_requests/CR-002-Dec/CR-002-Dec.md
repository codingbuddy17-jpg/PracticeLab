# CR-002-Dec — Accuracy (DPO) counts every code's POA, the same in both modules

**Month: December 2026**

| | |
|---|---|
| **Commit** | `6a1954f` |
| **Kind** | B (backend only). No schema change |
| **Module** | Coder Accuracy (DPO) (`grading_engine.compute_dpo_ip`); auditor Accuracy (DPO) (`audit_scoring.score_review`) |
| **Score impact** | **Yes**, for newly graded and re-graded work only. Stored scores are not rescored |
| **Decided by** | The user, 2026-12-01 |

## Rules

1. **Every code on the chart is one POA opportunity, exempt codes included.** A POA-exempt code (key POA `E`, per the CMS list) is never graded, so it always counts as correct.
   - **Coder:** before this CR, exempt codes were skipped. They are now counted as correct opportunities.
2. **Auditor overall Accuracy (DPO) = code lines + POA judgements, pooled**, which is the coder DPO's definition (diagnosis + POA + procedure).
   - Before this CR, POA was reported separately and left out of the auditor's overall figure.
3. **A POA error is a POA defect, not a defective code line** (auditor), exactly as the coder's diagnosis section scores the code and POA separately.
4. **Modifier and MDM** are still reported for auditors, not added to the overall figure.

## Measured effect (auditor who changes nothing, 20 generated IP charts)

| Clean share | Accuracy (DPO) before → after | Audit Score before → after | Verdict |
|---|---|---|---|
| 30% (default) | 85.7% → 91.5% | 57.8% → 60.8% | FAIL both |
| 50% | 90.2% → 94.3% | 70.1% → 72.1% | FAIL both |

Accuracy (DPO) alone is therefore not a pass signal for an auditor. The verdict stays on the Audit Score, which blends in detection, and that keeps a passive auditor failing. A guarding test asserts it.

## Verified

- `test_auditor_dpo_poa.py` covers: a POA error is not a code-line defect; overall = lines + POA; exempt codes count as correct; nothing is added outside inpatient.
- `test_poa_exempt.py`: an exempt coder code is a POA opportunity that cannot be wrong.
- `test_audit_roundtrip.py`: the passive-auditor ceiling and that it still fails.

## IT action

- **Same Python backend:** `git am code.patch` and deploy.
- **Rebuilt backend:** implement rules 1–4 in both DPO calculations.

Re-grade a session to see its figures under the new rule.
