"""The closing summary on coder and auditor performance reports (2026-12)."""
from services.performance_summary import write_summary


def test_strong_weak_and_poor_areas_are_each_named_with_their_basis():
    lines = write_summary("coder", 72, 80, [
        {"label": "CPT coding", "key": "CPT", "score": 96, "basis": "24/25"},
        {"label": "Diagnosis coding", "key": "SDx", "score": 74, "basis": "17/23"},
        {"label": "POA", "key": "POA", "score": 40, "basis": "4/10"},
    ], [{"code": "I50.21", "description": "Acute systolic heart failure"}])
    text = " ".join(lines)
    assert "below the 80% pass mark" in text
    assert "You did well in CPT coding (96%, 24/25)" in text
    assert "Needs improvement: Diagnosis coding (74%, 17/23)" in text and "Section III" in text
    assert "A real gap in POA (40%, 4/10)" in text and "basics" in text
    assert "I50.21 (Acute systolic heart failure)" in text
    assert len(lines) <= 6


def test_an_auditor_summary_speaks_of_auditing():
    text = " ".join(write_summary("auditor", 95, 90, [
        {"label": "Adding missing codes", "key": "Add", "score": 50, "basis": "1/2"}]))
    assert "strong auditing" in text or "pass" in text
    assert "spotting codes the record supports" in text


def test_nothing_scored_says_so():
    assert write_summary("coder", None, 80, []) == ["There is no scored coding work in this period yet."]
