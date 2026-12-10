"""
What an auditor's performance report says beyond the headline (2026-12):
the codes they most often missed (with what each code means, as the coder
report has always shown) and the areas they do well or need to work on.
"""
from collections import Counter
from typing import List


def missed_codes(db, results, top: int = 5) -> List[dict]:
    """Codes behind introduced errors the auditor missed or corrected wrongly."""
    from services.code_enrichment import enrich_codes, lookup
    counts, section = Counter(), {}
    for r in results:
        for m in (r.feedback or []):
            if m.get("outcome") not in ("missed", "detected_not_corrected"):
                continue
            p = m.get("planting") or {}
            if (p.get("field") or "code") not in ("code", ""):
                continue
            code = p.get("correct_value") if p.get("action") != "Delete" else p.get("claim_value")
            if not code:
                continue
            counts[code] += 1
            section.setdefault(code, p.get("section"))
    codes = [c for c, _n in counts.most_common(top)]
    try:
        described = enrich_codes(db, [(section.get(c), c) for c in codes])
    except Exception:  # noqa: BLE001 — a description is an aid, never a failure
        described = {}
    return [{"code": c, "count": counts[c], "section": section.get(c),
             # The short description: these land in narrow report columns,
             # which is what CMS's short form is for (as the coder reports).
             "description": ((lookup(described, section.get(c), c) or {}).get("short_description")
                             or (lookup(described, section.get(c), c) or {}).get("description") or "")}
            for c in codes]


def areas(summary: dict) -> List[dict]:
    """Every scored area of an auditor's work, with its basis — DPO sections,
    POA, and detection by kind of error."""
    out = []
    from services.audit_export import procedure_label
    secs = summary.get("sections") or {}
    present = [k for k, b in secs.items() if (b or {}).get("total")]
    labels = {"PDx": "Principal diagnosis", "SDx": "Secondary diagnoses", "E/M": "E/M code",
              "PCS": procedure_label("PCS", present, "Procedures"),
              "CPT": procedure_label("CPT", present, "Procedures")}
    for key, body in secs.items():
        if body.get("total"):
            out.append({"label": labels.get(key, key), "key": key, "score": body.get("score"),
                        "basis": f"{body.get('correct', 0)}/{body['total']}"})
    for key in ("POA", "Modifier"):
        body = (summary.get("attributes") or {}).get(key)
        if body and body.get("total"):
            out.append({"label": key, "key": key, "score": body.get("score"),
                        "basis": f"{body.get('correct', 0)}/{body['total']}"})
    for key, label in (("add", "Adding missing codes"), ("revise", "Revising wrong codes"),
                       ("delete", "Deleting unsupported codes")):
        cell = summary.get(key) if isinstance(summary.get(key), dict) else {
            "accuracy": summary.get(f"{key}_accuracy"), "found": summary.get(f"{key}_found"),
            "planted": summary.get(f"{key}_planted")}
        if cell and cell.get("planted"):
            out.append({"label": label, "key": key.title(), "score": cell.get("accuracy"),
                        "basis": f"{cell.get('found', 0)}/{cell['planted']}"})
    return out
