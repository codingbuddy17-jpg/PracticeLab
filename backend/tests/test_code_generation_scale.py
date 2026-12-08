"""
Access codes for a whole batch, in all three modules.

Two things are guarded here. A code already carried by any session is never
issued again: auditor allocation drew codes with no check at all, so one clash
failed the whole allocation on the unique index. And generating a batch's
codes costs a fixed handful of statements whatever the batch size: one-per-
person lookups were ~3 round trips each, which a remote database turns into
minutes and a 1,000-person batch into a timeout.

Statements are counted by ROW (one per parameter set of an executemany),
because psycopg2 sends an executemany one row per round trip and counting
calls would hide exactly that.
"""
import json
from itertools import chain

from sqlalchemy import event, text

from conftest import seed_question_pool
from models import AuditSession
from services.session_tokens import unique_tokens
from test_practice_submission_phase3a import _audit_batch, _audit_chart


def _statements(engine, fn):
    seen = {"n": 0}

    def count(conn, cursor, statement, params, context, executemany):
        # A true executemany carries a list of parameter SETS and costs one
        # round trip per set on psycopg2. SQLAlchemy's own row-at-a-time ORM
        # inserts arrive flagged executemany with ONE row's parameters, and
        # each of those is its own statement.
        sets = executemany and params and isinstance(params[0], (list, tuple, dict))
        seen["n"] += len(params) if sets else 1
    event.listen(engine, "before_cursor_execute", count)
    try:
        out = fn()
    finally:
        event.remove(engine, "before_cursor_execute", count)
    return seen["n"], out


def _feeder(*codes):
    it = iter(codes)
    return lambda: next(it)


# ── the helper ──────────────────────────────────────────────────────────────

def test_unique_tokens_redraws_a_code_already_in_use(db, client):
    _audit_batch(client, [_audit_chart(db, 81).id], clean_share=0)
    taken = db.query(AuditSession).first().token
    got = unique_tokens(db, _feeder(taken, "AUD-NEWW0001", "AUD-NEWW0002"),
                        "audit_sessions", "token", 2)
    assert got == ["AUD-NEWW0001", "AUD-NEWW0002"]


def test_unique_tokens_never_repeats_within_one_batch(db):
    got = unique_tokens(db, _feeder("AUD-SAME0001", "AUD-SAME0001", "AUD-OTHR0002"),
                        "audit_sessions", "token", 2)
    assert got == ["AUD-SAME0001", "AUD-OTHR0002"]


# ── auditor: the bug ────────────────────────────────────────────────────────

def test_auditor_allocation_survives_a_code_clash(db, client, monkeypatch):
    first = _audit_batch(client, [_audit_chart(db, 82).id], clean_share=0)
    taken = db.query(AuditSession).filter(AuditSession.batch_id == first["batch_id"]).one().token
    import services.audit_allocation as aa
    real = aa.new_token
    feed = chain([taken], iter(real, None))
    monkeypatch.setattr(aa, "new_token", lambda prefix="AUD": next(feed))
    import routers.auditor_pkg.batches as ab
    monkeypatch.setattr(ab, "new_token", aa.new_token)

    # Before the fix this second allocation reused `taken` and failed outright.
    second = _audit_batch(client, [_audit_chart(db, 83).id], clean_share=0)
    tokens = [s.token for s in db.query(AuditSession).all()]
    assert len(tokens) == len(set(tokens)) == 2
    assert second["batch_id"] != first["batch_id"]


# ── fixed cost whatever the batch size ──────────────────────────────────────

def _practicelab_batch(db, n, tag):
    from models import (Batch, BatchAllocationCycle, BatchChart, BatchStatus, Chart,
                        ChartStatus, Difficulty, Specialty)
    c = Chart(chart_number=f"GEN{tag}", specialty=Specialty.IP_DRG, category="C",
              difficulty=Difficulty.INTERMEDIATE, status=ChartStatus.ACTIVE, uploaded_by="t")
    b = Batch(name=f"Gen{tag}", specialty=Specialty.IP_DRG, status=BatchStatus.OPEN,
              created_by="t", charts_per_coder=1, is_direct_assignment=False,
              use_weighted=True, use_dpo=False, force_closed=False)
    db.add_all([c, b]); db.flush()
    cy = BatchAllocationCycle(batch_id=b.id, cycle_number=1, run_by="t", charts_per_coder=1)
    db.add(cy); db.flush()
    db.add_all([BatchChart(batch_id=b.id, cycle_id=cy.id, chart_id=c.id, coder_name=f"Coder {i}")
                for i in range(n)])
    db.commit()
    return b.id


def _generate_practice(client, batch_id):
    r = client.post("/practicelab/practice-sessions/generate-tokens", json={"batch_id": batch_id})
    assert r.status_code == 200, r.text
    return r.json()["tokens"]


def test_practicelab_codes_cost_the_same_for_3_or_40(db, client, engine):
    b_small, b_large = _practicelab_batch(db, 3, "S"), _practicelab_batch(db, 40, "L")
    small, out_s = _statements(engine, lambda: _generate_practice(client, b_small))
    large, out_l = _statements(engine, lambda: _generate_practice(client, b_large))
    assert len(out_l) == 40 and len({t["token"] for t in out_l}) == 40
    assert large == small, (small, large)


def test_practicelab_regenerating_reuses_codes(db, client):
    bid = _practicelab_batch(db, 4, "R")
    first = {t["coder_name"]: t["token"] for t in _generate_practice(client, bid)}
    again = _generate_practice(client, bid)
    assert all(t["reused"] and t["token"] == first[t["coder_name"]] for t in again)
    rows = db.execute(text("SELECT chart_ids FROM practice_sessions WHERE batch_id=:b"), {"b": bid}).fetchall()
    assert len(rows) == 4 and all(len(json.loads(r[0])) == 1 for r in rows)


def _generate_assessment(client, n, name):
    r = client.post("/assessment/generate", json={
        "assessment_name": name, "batch_name": name,
        "coders": [{"coder_name": f"Cand {i}", "employee_id": f"E{i}"} for i in range(n)],
        "duration_minutes": 30, "total_questions": 5,
        "specialty_mix": [{"specialty": "IP-DRG", "pct": 1.0, "topic_filter": ""}],
        "difficulty_mode": "auto", "generated_by": "t", "save_config": False, "randomise": True,
    })
    assert r.status_code == 200, r.text
    return r.json()


def test_assessment_codes_cost_the_same_for_3_or_40(db, client, engine):
    seed_question_pool(db)
    small, _ = _statements(engine, lambda: _generate_assessment(client, 3, "S"))
    large, gen = _statements(engine, lambda: _generate_assessment(client, 40, "L"))
    codes = [s["session_token"] for s in gen["sessions"]]
    assert len(codes) == len(set(codes)) == 40
    assert large == small, (small, large)
    # Each code still opens its own person's paper.
    st = client.post(f"/assessment/take/{codes[7]}/start", params={"device": "d"})
    assert st.status_code == 200 and st.json()["coder_name"] == "Cand 7"


def test_assessment_session_create_costs_the_same_for_3_or_40(db, client, engine):
    """The older 'create sessions for a generated paper' route, same rule."""
    seed_question_pool(db)

    def fresh(n, name):
        gen = _generate_assessment(client, n, name)
        r = client.delete(f"/assessment/{gen['assessment_id']}/sessions",
                          headers={"X-Admin-Passphrase": "test-passphrase"})
        assert r.status_code == 200, r.text
        return gen["assessment_id"]

    def create(aid, n):
        r = client.post("/assessment/sessions/create", json={
            "assessment_id": aid, "duration_minutes": 30,
            "coders": [{"coder_name": f"Cand {i}", "employee_id": f"E{i}"} for i in range(n)]})
        assert r.status_code == 200, r.text
        return r.json()["sessions"]

    a_small, a_large = fresh(3, "CS"), fresh(40, "CL")
    small, _ = _statements(engine, lambda: create(a_small, 3))
    large, made = _statements(engine, lambda: create(a_large, 40))
    assert len({s["session_token"] for s in made}) == 40
    assert large == small, (small, large)
    st = client.post(f"/assessment/take/{made[5]['session_token']}/start", params={"device": "d"})
    assert st.status_code == 200 and st.json()["coder_name"] == "Cand 5"
