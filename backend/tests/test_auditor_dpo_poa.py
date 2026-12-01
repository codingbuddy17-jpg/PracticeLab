"""
Auditor Accuracy (DPO) counts POA as its own opportunity (2026-12), as the
coder's DPO does: a POA error is a POA defect, not a defective code line,
and overall = (code lines + POA) pooled.
"""
from services.audit_scoring import score_review

CLAIM = {"pdx_code": "J18.9", "sdx": [{"code": "I10", "poa": "Y"}, {"code": "E11.9", "poa": "Y"}]}


def test_a_poa_error_is_a_poa_defect_not_a_wrong_code_line():
    poa_error = {"section": "SDx", "action": "Revise", "field": "poa", "line": 0,
                 "claim_value": "Y", "correct_value": "N"}
    r = score_review(CLAIM, [poa_error], [{"planting": poa_error, "outcome": "missed"}], [], True)
    assert r["sections"]["SDx"]["correct"] == r["sections"]["SDx"]["total"], "the code was right"
    assert r["attributes"]["POA"]["correct"] == r["attributes"]["POA"]["total"] - 1
    lines = sum(v["total"] for v in r["sections"].values())
    assert r["total"] == lines + r["attributes"]["POA"]["total"]
    assert r["correct"] == r["total"] - 1


def test_outside_inpatient_poa_adds_nothing():
    r = score_review(CLAIM, [], [], [], False)
    assert "POA" not in r["attributes"]
    assert r["total"] == sum(v["total"] for v in r["sections"].values())


def test_a_poa_exempt_line_counts_as_a_correct_poa_opportunity():
    """Every code counts, exempt included — as the coder's DPO (2026-12)."""
    claim = {"pdx_code": "J18.9", "pdx_poa": "Y",
             "sdx": [{"code": "I10", "poa": "Y"}, {"code": "Z79.4", "poa": "E"}]}
    r = score_review(claim, [], [], [], True)
    assert r["attributes"]["POA"]["total"] == 3
    assert r["attributes"]["POA"]["correct"] == 3
