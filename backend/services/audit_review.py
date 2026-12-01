"""
The auditor's post-submit review, in the same shape as the coder's.

services/practice_review.build_review gives a coder every line, right and
wrong, classified by section; the screen (components/SubmissionReview.tsx)
folds correct lines away and shows the rest. This builds the identical
structure for an audited chart (2026-12), so the auditor's results screen and
export are the coder's, line for line:

    Answer key column  -> what the line SHOULD read (after correction)
    Coded column       -> what the auditor LEFT it as (their correction, or
                          the claim untouched)
    status             -> correct   : right as left (untouched, or fixed)
                          missed    : an error left in, or a code not added
                          wrong     : found, but corrected to the wrong value
                          extra     : changed when it was right ("not needed")

Every claim line appears, so a chart's line count says nothing about how many
errors it carried: an untouched correct line and a corrected one both read
Correct. That keeps the module's rule — the auditor never learns a chart's
planting count — while showing them their whole chart, as a coder sees theirs.
"""
from typing import Dict, List, Optional, Tuple

_SECTIONS = (("PDx", "pdx", "Principal Diagnosis"),
             ("SDx", "sdx", "Secondary Diagnoses"),
             ("PCS", "pcs", "Procedures (ICD-10-PCS)"),
             ("CPT", "cpt", "CPT / HCPCS"))


def _claim_lines(claim: dict, section: str) -> List[dict]:
    if section == "PDx":
        code = str(claim.get("pdx_code") or "").strip()
        return [{"code": code, "poa": claim.get("pdx_poa")}] if code else []
    rows = claim.get(section.lower()) or []
    return [r for r in rows if isinstance(r, dict) and str(r.get("code") or "").strip()]


def _show(line: dict, section: str) -> str:
    bits = [str(line.get("code") or "")]
    if section in ("PDx", "SDx") and line.get("poa"):
        bits.append("POA " + str(line["poa"]))
    if line.get("modifier"):
        bits.append("mod " + str(line["modifier"]))
    return "  ".join(b for b in bits if b)


def _apply(line: dict, change: dict, section: str) -> str:
    """The line as it reads after `change` (a planting's truth or a finding)."""
    if change.get("action") == "Delete":
        return "(deleted)"
    field = (change.get("field") or "code").lower()
    new = dict(line)
    value = change.get("correct_value")
    if field in ("code", "") and value:
        new["code"] = value
    elif field in ("poa", "modifier", "units") and value is not None:
        new[field] = value
    return _show(new, section)


def _line_of(entry: dict) -> Optional[int]:
    line = entry.get("line")
    return line if isinstance(line, int) else (0 if entry.get("section") == "PDx" else None)


def build_audit_review(claim: dict, feedback: list) -> dict:
    """ChartReview-shaped dict for one audited chart."""
    claim = claim or {}
    by_line: Dict[Tuple[str, int], List[dict]] = {}
    adds: Dict[str, List[dict]] = {}
    for m in feedback or []:
        kind = m.get("outcome")
        e = (m.get("finding") if kind == "over_call" else m.get("planting")) or {}
        sec = e.get("section")
        if e.get("action") == "Add" or _line_of(e) is None:
            adds.setdefault(sec, []).append(m)
        else:
            by_line.setdefault((sec, _line_of(e)), []).append(m)

    sections = []
    for sec, key, title in _SECTIONS:
        rows = []
        for i, line in enumerate(_claim_lines(claim, sec)):
            shown = _show(line, sec)
            status, should, left, note = "correct", shown, shown, ""
            for m in by_line.get((sec, i), []):
                kind = m.get("outcome")
                p = m.get("planting") or {}
                f = m.get("finding") or {}
                if kind == "correct":
                    should = left = _apply(line, p, sec)
                    note = f"Found and corrected (was {shown})"
                elif kind == "missed":
                    status, should, left = "missed", _apply(line, p, sec), shown
                    note = "Left as coded — this line needed a change"
                elif kind == "detected_not_corrected":
                    status, should, left = "wrong", _apply(line, p, sec), _apply(line, f, sec)
                    note = f"Found, but corrected wrongly (was {shown})"
                elif kind == "over_call":
                    status, should, left = "extra", shown, _apply(line, f, sec)
                    note = "Not needed — the line was right as coded"
            rows.append({"item": sec, "key": should, "coded": left,
                         "status": status, "note": note})
        for m in adds.get(sec, []):
            kind = m.get("outcome")
            p = m.get("planting") or {}
            f = m.get("finding") or {}
            if kind == "over_call":
                rows.append({"item": sec, "key": "", "coded": _apply({}, f, sec),
                             "status": "extra", "note": "Added, but not needed"})
            elif kind == "correct":
                v = _apply({}, p, sec)
                rows.append({"item": sec, "key": v, "coded": v, "status": "correct",
                             "note": "Missing code — found and added"})
            elif kind == "detected_not_corrected":
                rows.append({"item": sec, "key": _apply({}, p, sec), "coded": _apply({}, f, sec),
                             "status": "wrong", "note": "Added, but not the right code"})
            else:
                rows.append({"item": sec, "key": _apply({}, p, sec), "coded": "",
                             "status": "missed", "note": "Missing code — not added"})
        if rows:
            sections.append({"key": key, "title": title, "group": "Coding", "rows": rows,
                             "points": None, "max_points": None, "note": None})

    # Anything outside the four code sections (E/M level, MDM reasoning) has no
    # claim LINE to list, so it is shown from its outcomes alone — still the
    # same row shape, so nothing an auditor was scored on goes unshown.
    known = {k for k, _x, _y in _SECTIONS}
    other = []
    for (sec, _i), ms in list(by_line.items()) + [((s2, None), ms2) for s2, ms2 in adds.items()]:
        if sec in known:
            continue
        for m in ms:
            kind = m.get("outcome")
            p = m.get("planting") or {}
            f = m.get("finding") or {}
            src = f if kind == "over_call" else p
            label = f"{sec} {src.get('field') or ''}".strip()
            status = {"correct": "correct", "missed": "missed",
                      "detected_not_corrected": "wrong", "over_call": "extra"}.get(kind, "missed")
            other.append({"item": label, "key": "" if kind == "over_call" else str(p.get("correct_value") or ""),
                          "coded": str((f or {}).get("correct_value") or "") if kind != "missed" else str(p.get("claim_value") or ""),
                          "status": status, "note": ""})
    if other:
        sections.append({"key": "other", "title": "E/M and reasoning", "group": "Reasoning",
                         "rows": other, "points": None, "max_points": None, "note": None})

    summary = {"correct": 0, "wrong": 0, "missed": 0, "extra": 0, "different": 0}
    for s in sections:
        for r in s["rows"]:
            if r["status"] in summary:
                summary[r["status"]] += 1
    return {"sections": sections, "summary": summary}
