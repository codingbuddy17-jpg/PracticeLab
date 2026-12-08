"""
Training Need Identification for one assessment batch.

Built once and read by the batch drill-down, the batch PDF and the batch TNI
workbook, so the three cannot disagree. Rule-based throughout, and it uses
only what the question bank already stores — topic, question type,
difficulty, the options and the key — plus which option each person chose.

What it answers, per topic:
  * how weak (RAG 85 / 75), and how much evidence that rests on — every
    answered topic is banded from this batch's own answers, and one with fewer
    than MIN_ANSWERS answers or MIN_QUESTIONS questions is tagged LIMITED: its
    action is "re-check on the next paper", never a group session or named
    1:1s, because a small batch must still get a readable TNI but three
    answers are not grounds for calling people out;
  * whether the questions themselves are suspect before the people are blamed
    (the same signals the Question Signals tab uses, plus "the batch's
    strongest coders miss it too");
  * why — the most-missed questions and the wrong answer most often chosen,
    word for word, and the split by question type and difficulty;
  * what to do — group refresher, 1:1 coaching for named people, or review
    the questions;
  * whether it moved — the topic on each paper of the batch, in date order.

And per coder: their three weakest topics, with the questions they missed and
what they chose. Trainer only: nothing here is sent to a coder.

Topics are free text, so spelling variants ("Sepsis", "sepsis ") are merged
by `topic_key`; the label shown is the spelling used most.
"""
import re
from collections import Counter
from typing import Dict, Iterable, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from models import (
    AssessmentResponse, AssessmentSession, GeneratedAssessmentStudent,
)
from services.assessment_scoring import answered, effective_correct, is_voided
from services.assessment_question_summary import option_text, parse_paper

# RAG bands for topic accuracy — the user's, 2026-12. A training judgement,
# deliberately not any paper's pass mark, so batches stay comparable.
GREEN_AT = 85.0
AMBER_AT = 75.0

# Least evidence before a topic's band is acted on. Below it the topic is still
# banded, tagged limited, and its action is a re-check rather than training.
MIN_ANSWERS = 5
MIN_QUESTIONS = 2
# Least a coder needs in a topic before it can appear on their action list.
MIN_CODER_ANSWERS = 2
# A paper cell in the progress grid with fewer answers is banded but tagged
# limited, and no change or trend is measured from it.
MIN_CELL_ANSWERS = 3
# How many weakest topics go on each coder's action list.
ACTION_TOPICS = 3
# How many missed questions are shown per topic / per action-list topic.
MISSED_PER_TOPIC = 3

UNKNOWN = "Unknown"


# ── topic names ─────────────────────────────────────────────────────────────

def topic_key(raw) -> str:
    """The identity of a topic: case and spacing ignored."""
    return re.sub(r"\s+", " ", str(raw or "")).strip().casefold() or UNKNOWN.casefold()


class TopicNames:
    """
    Collects every spelling seen and labels each topic by the commonest one
    (ties: alphabetical, so the label is stable between runs).
    """

    def __init__(self):
        self._seen: Dict[str, Counter] = {}

    def add(self, raw) -> str:
        k = topic_key(raw)
        shown = re.sub(r"\s+", " ", str(raw or "")).strip() or UNKNOWN
        self._seen.setdefault(k, Counter())[shown] += 1
        return k

    def label(self, key: str) -> str:
        c = self._seen.get(key)
        if not c:
            return UNKNOWN
        return sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]

    def spellings(self, key: str) -> List[str]:
        return sorted(self._seen.get(key, {}))


def canonical_topics(raws: Iterable) -> Dict[str, str]:
    """Map each raw spelling to its merged label — for readers that only relabel."""
    names = TopicNames()
    raws = list(raws)
    for r in raws:
        names.add(r)
    return {(r or ""): names.label(topic_key(r)) for r in raws}


def rag(acc: Optional[float]) -> Optional[str]:
    if acc is None:
        return None
    if acc >= GREEN_AT:
        return "green"
    if acc >= AMBER_AT:
        return "amber"
    return "red"


def _pct(c: int, t: int) -> Optional[float]:
    return round(c / t * 100, 1) if t else None


# ── question signals (shared with the Question Signals tab) ─────────────────

def question_signal(acc: Optional[float], misleading: bool, blank: int, attempts: int) -> str:
    """
    One label per question, describing what to DO about it.

    Ordered by what overrides what: a question people cannot answer at all is a
    different problem from one they answer wrongly, and a misleading question
    has to be named before it is filed under "hard" and taught harder.
    """
    if attempts and blank / attempts >= 0.25:
        return "skipped"          # a quarter walked past it — unclear or too long
    if misleading:
        return "misleading"       # a wrong option outdrew the right one
    if acc is None:
        return "unscored"
    if acc <= 30:
        return "very_hard"        # teach it, or check the key
    if acc >= 95:
        return "too_easy"         # it is no longer measuring anything
    return "healthy"


def signal_key(assessment_id: int, question_id: str) -> tuple:
    """
    Bank questions aggregate by their global id; standalone paper questions do
    not — SA-0001 only means anything inside one generated paper.
    """
    if str(question_id).startswith("SA-"):
        return ("standalone", assessment_id, question_id)
    return ("bank", question_id)


def _ref(key: tuple) -> str:
    return "|".join(str(p) for p in key)


SUSPECT_SIGNALS = {"misleading", "skipped", "very_hard"}
SIGNAL_TEXT = {
    "misleading": "a wrong option outdrew the right one",
    "skipped": "a quarter or more left it blank",
    "very_hard": "30% or fewer got it right",
    "strong_miss": "the batch's strongest coders miss it too",
}

GAP_TEXT = {
    "check_questions": "Check the questions first",
    "group": "Whole group",
    "individual": "1:1 coaching",
    "watch": "Watch",
    "recheck": "Re-check on the next paper",
}


# ── chart library matches ───────────────────────────────────────────────────

def chart_matches(db: Session, topic_labels: List[str]) -> Dict[str, dict]:
    """
    Active Chart Library charts whose category contains the topic, matched the
    way the allocator matches (case-insensitive substring), so the count is
    what a trainer would get by typing the topic into a batch filter.

    One query for the whole batch: categories are few and charts many, so the
    distinct (category, specialty) counts are fetched once and matched here.
    """
    from models import Chart
    from models.charts import ChartStatus
    rows = (db.query(Chart.category, Chart.specialty, func.count(Chart.id))
            .filter(Chart.status == ChartStatus.ACTIVE)
            .group_by(Chart.category, Chart.specialty).all())
    out: Dict[str, dict] = {}
    for label in topic_labels:
        needle = label.strip().casefold()
        # Too short to mean anything as a substring, or no topic at all.
        if len(needle) < 3 or needle == UNKNOWN.casefold():
            continue
        total, by_spec = 0, Counter()
        for cat, spec, n in rows:
            if needle in str(cat or "").casefold():
                total += n
                by_spec[getattr(spec, "value", spec) or UNKNOWN] += n
        if total:
            out[label] = {"total": total, "by_specialty": dict(by_spec.most_common())}
    return out


# ── the build ───────────────────────────────────────────────────────────────

def build_tni(db: Session, assessments: list, with_charts: bool = True,
              specialty: Optional[str] = None) -> dict:
    """
    Everything the TNI shows for one batch (a list of Assessment rows).

    With `specialty`, only questions of that specialty are read, so every
    topic, question, coder action and progress cell is about it alone.

    Counting follows the module's rules: submitted sessions only, a trainer's
    correction is the verdict, a voided question counts for no one, and an
    unanswered question is not in an accuracy denominator.
    """
    assessments = sorted(assessments, key=lambda a: (a.generated_at is None, a.generated_at, a.id))
    aids = [a.id for a in assessments]
    paper_order = {a.id: i for i, a in enumerate(assessments)}

    sessions = db.query(AssessmentSession).filter(
        AssessmentSession.assessment_id.in_(aids or [-1]),
        AssessmentSession.status == "submitted",
    ).all()
    responses = db.query(AssessmentResponse).filter(
        AssessmentResponse.session_id.in_([s.id for s in sessions] or [-1])
    ).all()
    by_session: Dict[int, Dict[str, AssessmentResponse]] = {}
    for r in responses:
        by_session.setdefault(r.session_id, {})[r.question_id] = r

    slots = db.query(GeneratedAssessmentStudent).filter(
        GeneratedAssessmentStudent.assessment_id.in_(aids or [-1])
    ).all()
    papers = {s.id: parse_paper(s.questions_json) for s in slots}
    first_paper: Dict[int, list] = {}
    for s in slots:
        first_paper.setdefault(s.assessment_id, papers[s.id])

    names = TopicNames()
    # Every answer, flattened once; everything below is a fold over this.
    answers: List[dict] = []
    qinfo: Dict[tuple, dict] = {}

    def coder_id(s) -> str:
        return (s.employee_id or "").strip() or f"name:{(s.coder_name or '').strip().casefold()}"

    labels: Dict[str, dict] = {}
    named = set()
    for s in sessions:
        cid = coder_id(s)
        labels.setdefault(cid, {"coder_name": s.coder_name, "employee_id": s.employee_id})
        paper = papers.get(s.student_slot_id) or first_paper.get(s.assessment_id) or []
        mine = by_session.get(s.id, {})
        for q in paper:
            qid = q.get("question_id")
            if not qid or is_voided(q):
                continue
            if specialty and (q.get("specialty") or UNKNOWN) != specialty:
                continue
            # Label by the commonest spelling across distinct questions (as
            # canonical_topics does), not across answers, so this and the
            # drill's matrix name a merged topic the same way.
            if (s.assessment_id, qid) not in named:
                named.add((s.assessment_id, qid))
                names.add(q.get("topic"))
            tk = topic_key(q.get("topic"))
            sk = signal_key(s.assessment_id, qid)
            info = qinfo.get(sk)
            if info is None:
                info = qinfo[sk] = {
                    "ref": _ref(sk), "question_id": qid,
                    "question_text": q.get("question_text", ""),
                    "topic_key": tk,
                    "question_type": q.get("question_type") or UNKNOWN,
                    "difficulty": q.get("difficulty") or UNKNOWN,
                    "key_text": option_text(q, q.get("correct_answer")),
                    "served": 0, "blank": 0, "answers": 0, "correct": 0,
                    "chosen": Counter(),
                }
            info["served"] += 1
            r = mine.get(qid)
            if r is None or not answered(r):
                info["blank"] += 1
                continue
            ok = effective_correct(r)
            chose = option_text(q, r.selected_answer)
            info["answers"] += 1
            info["correct"] += int(ok)
            if chose:
                info["chosen"][chose] += 1
            answers.append({"coder": cid, "topic": tk, "q": sk, "ok": ok,
                            "chose": chose, "paper": paper_order[s.assessment_id],
                            "type": info["question_type"], "diff": info["difficulty"]})

    # ── per coder overall, for "strong coders miss it too" ──
    coder_tot: Dict[str, List[int]] = {}
    for a in answers:
        t = coder_tot.setdefault(a["coder"], [0, 0])
        t[0] += int(a["ok"])
        t[1] += 1
    ranked = sorted((c for c, t in coder_tot.items() if t[1]),
                    key=lambda c: -(coder_tot[c][0] / coder_tot[c][1]))
    strong = set(ranked[:len(ranked) // 4]) if len(ranked) >= 8 else set()

    # ── questions ──
    strong_on_q: Dict[tuple, List[int]] = {}
    for a in answers:
        if a["coder"] in strong:
            t = strong_on_q.setdefault(a["q"], [0, 0])
            t[0] += int(a["ok"])
            t[1] += 1
    for sk, info in qinfo.items():
        acc = _pct(info["correct"], info["answers"])
        key_n = info["chosen"].get(info["key_text"], 0)
        wrong = [(t, n) for t, n in info["chosen"].most_common() if t != info["key_text"]]
        top_wrong = wrong[0] if wrong else None
        misleading = bool(top_wrong and top_wrong[1] > key_n)
        sig = question_signal(acc, misleading, info["blank"], info["served"])
        flags = [sig] if sig in SUSPECT_SIGNALS else []
        so = strong_on_q.get(sk)
        if so and so[1] >= 2 and so[0] / so[1] <= 0.5:
            flags.append("strong_miss")
        info.update({
            "accuracy_pct": acc, "signal": sig, "flags": flags,
            "wrong_count": info["answers"] - info["correct"],
            "top_wrong": {"text": top_wrong[0], "count": top_wrong[1]} if top_wrong else None,
        })

    def qview(info: dict) -> dict:
        return {k: info[k] for k in (
            "ref", "question_id", "question_text", "question_type", "difficulty", "key_text",
            "answers", "correct", "accuracy_pct", "wrong_count", "top_wrong", "flags", "signal")}

    # ── topics ──
    by_topic: Dict[str, List[dict]] = {}
    for a in answers:
        by_topic.setdefault(a["topic"], []).append(a)
    # Topics issued but never answered still appear: a gap, not an absence.
    for info in qinfo.values():
        by_topic.setdefault(info["topic_key"], [])

    n_papers = len(assessments)
    topics = []
    for tk, rows in by_topic.items():
        label = names.label(tk)
        correct = sum(int(a["ok"]) for a in rows)
        acc = _pct(correct, len(rows))
        qs = [info for info in qinfo.values() if info["topic_key"] == tk]
        answered_qs = [i for i in qs if i["answers"]]
        enough = len(rows) >= MIN_ANSWERS and len(answered_qs) >= MIN_QUESTIONS
        # Banded from whatever this batch answered; thin evidence is a tag on
        # the band, not a band of its own (user, 2026-12).
        band = rag(acc) if rows else None
        limited = bool(rows) and not enough

        def split(field):
            out = {}
            for a in rows:
                t = out.setdefault(a[field], [0, 0])
                t[0] += int(a["ok"])
                t[1] += 1
            return {k: {"correct": c, "total": t, "accuracy_pct": _pct(c, t)}
                    for k, (c, t) in sorted(out.items())}

        by_type = split("type")
        by_diff = split("diff")

        # Coders in this topic.
        per_coder: Dict[str, List[int]] = {}
        for a in rows:
            t = per_coder.setdefault(a["coder"], [0, 0])
            t[0] += int(a["ok"])
            t[1] += 1
        eligible = {c: t for c, t in per_coder.items() if t[1] >= MIN_CODER_ANSWERS}
        weak_coders = sorted(
            [c for c, t in eligible.items() if t[0] / t[1] * 100 < AMBER_AT],
            key=lambda c: (eligible[c][0] / eligible[c][1], labels[c]["coder_name"] or ""))

        suspect = [i for i in answered_qs if i["flags"]]
        suspect_answers = sum(i["answers"] for i in suspect)

        gap = None
        if limited and band != "green":
            gap = "recheck"
        elif enough and band != "green":
            if suspect and suspect_answers * 2 >= len(rows):
                gap = "check_questions"
            elif len(eligible) >= 3:
                gap = "group" if len(weak_coders) * 2 >= len(eligible) else (
                    "individual" if weak_coders else "watch")
            else:
                gap = "group" if band == "red" else "watch"

        missed = sorted([i for i in answered_qs if i["wrong_count"]],
                        key=lambda i: (i["accuracy_pct"], -i["answers"]))[:MISSED_PER_TOPIC]

        # Progress across the batch's papers, in date order.
        progress = []
        if n_papers > 1:
            prev = None
            for idx, a_row in enumerate(assessments):
                cell = [a for a in rows if a["paper"] == idx]
                c, t = sum(int(a["ok"]) for a in cell), len(cell)
                p = _pct(c, t)
                judged = t >= MIN_CELL_ANSWERS
                progress.append({
                    "paper": idx, "correct": c, "total": t, "accuracy_pct": p,
                    "band": rag(p) if t else None,
                    "limited": bool(t) and not judged,
                    "change": (round(p - prev, 1) if judged and prev is not None else None),
                })
                if judged:
                    prev = p

        topic = {
            "topic": label,
            "topic_key": tk,
            "spellings": names.spellings(tk),
            "accuracy_pct": acc,
            "correct": correct,
            "total": len(rows),
            "questions": len(answered_qs),
            "band": band,
            "enough_evidence": enough,
            "limited": limited,
            "limited_text": limited_text(len(rows), len(answered_qs)) if limited else None,
            "by_type": by_type,
            "by_difficulty": by_diff,
            "gap": gap,
            "gap_text": GAP_TEXT.get(gap),
            "coders_in_topic": len(eligible),
            "weak_coders": [dict(labels[c], correct=eligible[c][0], total=eligible[c][1],
                                 accuracy_pct=_pct(*eligible[c])) for c in weak_coders],
            "suspect_questions": [qview(i) for i in sorted(suspect, key=lambda i: i["accuracy_pct"] or 0)],
            "missed_questions": [qview(i) for i in missed],
            "progress": progress,
        }
        topic["insights"] = _insights(topic)
        topics.append(topic)

    # Within a band, the topics with enough evidence to act on come first.
    order = {"red": 0, "amber": 1, "green": 2, None: 3}
    topics.sort(key=lambda t: (order[t["band"]], t["limited"], t["accuracy_pct"] if t["accuracy_pct"] is not None else 999,
                               -t["total"]))

    if with_charts:
        matches = chart_matches(db, [t["topic"] for t in topics if t["band"] in ("red", "amber")])
        for t in topics:
            t["chart_matches"] = matches.get(t["topic"])

    # ── per coder action list ──
    topic_label = {t["topic_key"]: t["topic"] for t in topics}
    coder_topic: Dict[str, Dict[str, List[dict]]] = {}
    for a in answers:
        coder_topic.setdefault(a["coder"], {}).setdefault(a["topic"], []).append(a)
    actions = []
    for cid, tmap in coder_topic.items():
        cand = []
        for tk, rows in tmap.items():
            c, t = sum(int(a["ok"]) for a in rows), len(rows)
            acc = _pct(c, t)
            if t < MIN_CODER_ANSWERS or acc >= GREEN_AT:
                continue
            papers_seen = sorted({a["paper"] for a in rows})
            first = last = None
            if len(papers_seen) > 1:
                f_rows = [a for a in rows if a["paper"] == papers_seen[0]]
                l_rows = [a for a in rows if a["paper"] == papers_seen[-1]]
                first = _pct(sum(int(a["ok"]) for a in f_rows), len(f_rows))
                last = _pct(sum(int(a["ok"]) for a in l_rows), len(l_rows))
            # By reference: the question's text lives once in "questions", so a
            # batch of hundreds does not repeat it per coder.
            # One entry per question: a bank question served on two papers is
            # one question missed twice, not two questions.
            by_ref: Dict[str, dict] = {}
            for a in rows:
                if a["ok"]:
                    continue
                m = by_ref.setdefault(qinfo[a["q"]]["ref"], {"ref": qinfo[a["q"]]["ref"], "chose": [], "times": 0})
                m["times"] += 1
                ch = a["chose"] or "(no answer)"
                if ch not in m["chose"]:
                    m["chose"].append(ch)
            misses = [dict(m, chose=" / ".join(m["chose"])) for m in by_ref.values()]
            cand.append({
                "topic": topic_label.get(tk, names.label(tk)),
                "accuracy_pct": acc, "correct": c, "total": t, "band": rag(acc),
                "first_pct": first, "latest_pct": last,
                "missed": misses,
            })
        cand.sort(key=lambda x: (x["accuracy_pct"], -x["total"]))
        tot = coder_tot.get(cid, [0, 0])
        actions.append(dict(labels[cid], accuracy_pct=_pct(*tot), answers=tot[1],
                            topics=cand[:ACTION_TOPICS]))
    actions.sort(key=lambda x: (not x["topics"], x["accuracy_pct"] if x["accuracy_pct"] is not None else 999,
                                (x["coder_name"] or "").casefold()))

    counts = Counter(t["band"] for t in topics)
    return {
        "specialty": specialty,
        "bands": {"green_at": GREEN_AT, "amber_at": AMBER_AT},
        "evidence": {"min_answers": MIN_ANSWERS, "min_questions": MIN_QUESTIONS,
                     "min_coder_answers": MIN_CODER_ANSWERS, "min_cell_answers": MIN_CELL_ANSWERS},
        "papers": [{"index": i, "id": a.id, "name": a.assessment_name,
                    "generated_at": a.generated_at.isoformat() if a.generated_at else None}
                   for i, a in enumerate(assessments)],
        "strong_coder_count": len(strong),
        "summary": {
            "topics": len(topics),
            "red": counts.get("red", 0), "amber": counts.get("amber", 0),
            "green": counts.get("green", 0),
            "limited": sum(1 for t in topics if t["limited"]),
            "check_questions": sum(1 for t in topics if t["gap"] == "check_questions"),
            "coders_with_actions": sum(1 for a in actions if a["topics"]),
        },
        "topics": topics,
        "coder_actions": actions,
        # Every question the batch was scored on, keyed by ref — the action
        # list points here, and the workbook lists them all.
        "questions": {info["ref"]: dict(qview(info), topic=topic_label.get(info["topic_key"], UNKNOWN))
                      for info in qinfo.values()},
    }


def _insights(t: dict) -> List[str]:
    """Plain sentences a trainer can act on. Each rests on a stated count."""
    out: List[str] = []
    if not t["total"] or t["band"] == "green":
        return out
    if t.get("limited"):
        out.append(f"Limited data: {limited_text(t['total'], t['questions'])} in this batch. "
                   f"Re-check it on the next paper before planning training.")
        m = next((q for q in t["missed_questions"] if q["top_wrong"]), None)
        if m:
            out.append(f"Missed: \"{_clip(m['question_text'])}\" — {m['correct']} of {m['answers']} correct; "
                       f"the wrong answer chosen was \"{_clip(m['top_wrong']['text'], 90)}\" "
                       f"(answer: \"{_clip(m['key_text'], 90)}\").")
        return out

    sus = t["suspect_questions"]
    if sus:
        why = "; ".join(sorted({SIGNAL_TEXT[f] for q in sus for f in q["flags"] if f in SIGNAL_TEXT}))
        out.append(f"{len(sus)} of its {t['questions']} questions are flagged ({why}). "
                   f"Check them before teaching — re-key or void if the question is at fault.")

    m = next((q for q in t["missed_questions"] if q["top_wrong"] and q["wrong_count"] >= 2), None)
    if m:
        out.append(f"Most missed: \"{_clip(m['question_text'])}\" — {m['accuracy_pct']}% correct. "
                   f"{m['top_wrong']['count']} of its {m['wrong_count']} wrong answers chose "
                   f"\"{_clip(m['top_wrong']['text'], 90)}\" (answer: \"{_clip(m['key_text'], 90)}\").")

    # With the questions themselves in doubt, a split by type or difficulty is
    # measured off those questions — it would teach to a fault in the paper.
    if t["gap"] == "check_questions":
        return out

    ty = t["by_type"]

    def acc_of(d, k, n=3):
        v = d.get(k)
        return v["accuracy_pct"] if v and v["total"] >= n else None

    concept = acc_of(ty, "Conceptual")
    applied = [(k, acc_of(ty, k)) for k in ("Scenario", "Rule-based") if acc_of(ty, k) is not None]
    if concept is not None and concept >= GREEN_AT and any(a < AMBER_AT for _, a in applied):
        low = ", ".join(f"{k} {a}%" for k, a in applied if a < AMBER_AT)
        out.append(f"They know the rule but cannot apply it: Conceptual {concept}%, {low}. "
                   f"Practise on charts rather than re-teaching the rule.")
    elif concept is not None and concept < AMBER_AT:
        out.append(f"The rule itself is not learned: Conceptual questions {concept}%. Teach it.")

    di = t["by_difficulty"]
    easy, medium, hard = acc_of(di, "Easy"), acc_of(di, "Medium"), acc_of(di, "Hard")
    if easy is not None and easy < AMBER_AT:
        out.append(f"Foundational gap: even the Easy questions are at {easy}%.")
    elif (easy is not None and easy >= GREEN_AT and hard is not None and hard < AMBER_AT
          and (medium is None or medium >= GREEN_AT)):
        out.append(f"Only the Hard questions are missed ({hard}%, Easy {easy}%) — stretch, not a gap.")

    if t["gap"] == "group":
        out.append(f"Most of the batch is weak here ({len(t['weak_coders'])} of {t['coders_in_topic']} "
                   f"coders with {MIN_CODER_ANSWERS}+ answers are below {AMBER_AT:g}%): take it to the whole group.")
    elif t["gap"] == "individual":
        out.append(f"Only {len(t['weak_coders'])} of {t['coders_in_topic']} coders are below {AMBER_AT:g}%: "
                   f"coach them 1:1 rather than re-teaching the group.")

    pr = [p for p in t.get("progress") or [] if p["band"] and not p.get("limited")]
    if len(pr) >= 2:
        d = round(pr[-1]["accuracy_pct"] - pr[0]["accuracy_pct"], 1)
        if d:
            out.append(f"{'Improved' if d > 0 else 'Fell'} {abs(d)} points from the first paper to the latest "
                       f"({pr[0]['accuracy_pct']}% → {pr[-1]['accuracy_pct']}%).")
    return out


def limited_text(answers: int, questions: int) -> str:
    """The tag a limited topic carries, everywhere it is shown."""
    return (f"{answers} answer{'s' if answers != 1 else ''}, "
            f"{questions} question{'s' if questions != 1 else ''}")


def _clip(s: str, n: int = 110) -> str:
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"
