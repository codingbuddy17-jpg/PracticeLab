"""
The short closing summary on every performance report — coder and auditor
(2026-12, the user's request).

Written from the report's own figures by rules, not by a language model: the
same results always read the same way, nothing about a person leaves the
system, and there is no service or key to keep alive. Each sentence names an
area, its figure with the basis it came from, and what to work on — never a
judgement the numbers do not show.

Four to six sentences: where they stand, what they do well, what needs work,
what is a real gap and where to start, and the codes they miss most.
"""
from typing import List, Optional

# What to study, per area — the advice a trainer would give, in one phrase.
GUIDANCE = {
    "PDx": "principal diagnosis selection (ICD-10-CM Guidelines Section II)",
    "SDx": "secondary diagnosis reporting (Section III) and CC/MCC capture",
    "Diagnosis": "diagnosis selection and sequencing (Sections II and III)",
    "POA": "the POA reporting guidelines (Appendix I)",
    "PCS": "PCS root operation, body part and approach selection",
    "CPT": "CPT selection, modifiers and units",
    "Procedure": "procedure code selection",
    "DRG": "the codes that move the DRG (principal diagnosis and CC/MCC)",
    "Modifier": "modifier selection and NCCI pairing",
    "Add": "spotting codes the record supports but the claim leaves out",
    "Revise": "checking each code's specificity against the record",
    "Delete": "challenging codes the record does not support",
    "Query": "when a physician query is warranted",
    "E/M": "E/M level selection and medical decision making",
}


def _area(a: dict) -> str:
    basis = f", {a['basis']}" if a.get("basis") else ""
    return f"{a['label']} ({a['score']:.0f}%{basis})"


def _advice(a: dict) -> str:
    g = GUIDANCE.get(a.get("key") or a["label"])
    return f" — revisit {g}" if g else ""


def write_summary(role: str, overall: Optional[float], pass_line: float,
                  areas: List[dict], missed_codes: Optional[List[dict]] = None,
                  topics: Optional[List[dict]] = None) -> List[str]:
    """
    role: "coder" or "auditor". overall: the score the verdict uses.
    areas: [{label, key, score, basis}] — DPO elements, sections, actions.
    topics: [{label, score, basis}] — chart topics, weakest first or not.
    missed_codes: [{code, description, count}].
    Returns the sentences; the report sets them as one paragraph.
    """
    out: List[str] = []
    who = "coding" if role == "coder" else "auditing"
    if overall is None:
        return [f"There is no scored {who} work in this period yet."]

    strong_at = pass_line + max(5, (100 - pass_line) / 2)
    if overall >= strong_at:
        out.append(f"Overall this is strong {who}: {overall:.0f}% against a {pass_line:.0f}% pass mark.")
    elif overall >= pass_line:
        out.append(f"Overall a pass at {overall:.0f}% (pass mark {pass_line:.0f}%), with room to tighten up.")
    elif overall >= pass_line * 0.75:
        out.append(f"Overall {overall:.0f}% is below the {pass_line:.0f}% pass mark — close, and recoverable with focused work.")
    else:
        out.append(f"Overall {overall:.0f}% is well below the {pass_line:.0f}% pass mark; "
                   f"this needs structured work starting from the basics.")

    scored = [a for a in areas if a.get("score") is not None]
    good = sorted([a for a in scored if a["score"] >= strong_at], key=lambda a: -a["score"])[:2]
    weak = sorted([a for a in scored if pass_line * 0.7 <= a["score"] < pass_line], key=lambda a: a["score"])[:2]
    poor = sorted([a for a in scored if a["score"] < pass_line * 0.7], key=lambda a: a["score"])[:2]

    if good:
        out.append("You did well in " + " and ".join(_area(a) for a in good) + " — keep it up.")
    if weak:
        out.append("Needs improvement: " + "; ".join(_area(a) + _advice(a) for a in weak) + ".")
    if poor:
        out.append("A real gap in " + "; ".join(_area(a) + _advice(a) for a in poor)
                   + ". Start from the basics here before anything else.")
    if not weak and not poor and scored:
        out.append("No area sits below the pass mark.")

    weak_topics = [t for t in (topics or []) if t.get("score") is not None and t["score"] < pass_line]
    weak_topics.sort(key=lambda t: t["score"])
    if weak_topics:
        names = ", ".join(f"{t['label']} ({t['score']:.0f}%)" for t in weak_topics[:2])
        out.append(f"By chart topic, the weakest are {names}.")

    codes = [m for m in (missed_codes or []) if m.get("code")][:3]
    if codes:
        def one(m):
            d = (m.get("description") or "").strip()
            return f"{m['code']}{' (' + d[:48] + ')' if d else ''}"
        out.append("Most often missed: " + "; ".join(one(m) for m in codes) + ".")
    return out[:6]
