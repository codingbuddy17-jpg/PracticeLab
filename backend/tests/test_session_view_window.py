"""
A submitted PracticeLab or Auditor code opens for VIEW_DAYS after the person's
own submission, then not at all — the session screen and the person's own
workbook alike. Unsubmitted codes, trainer views and stored results are
untouched, and a reissued code does not restart the window.
"""
import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from models import AuditSession
from services.session_view_window import ENDED, VIEW_DAYS, view_ended
from test_practice_submission_phase3a import _audit_batch, _audit_chart

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


def test_window_rule():
    assert not view_ended("in_progress", None, NOW)
    assert not view_ended("submitted", NOW - timedelta(days=VIEW_DAYS, seconds=-1), NOW)
    assert view_ended("submitted", NOW - timedelta(days=VIEW_DAYS), NOW)
    # SQLite raw SQL returns text; naive values are UTC.
    assert view_ended("submitted", "2026-12-01 09:00:00", NOW)
    assert not view_ended("submitted", "2026-12-09 09:00:00", NOW)
    # No submission time recorded: fail closed.
    assert view_ended("submitted", None, NOW)


def _practice(db, status, submitted_at, token):
    from models import Batch, BatchStatus, Chart, ChartStatus, Difficulty, Specialty
    c = Chart(chart_number=f"VW{token[-3:]}", specialty=Specialty.IP_DRG, category="C",
              difficulty=Difficulty.INTERMEDIATE, status=ChartStatus.ACTIVE, uploaded_by="t")
    b = Batch(name="VW", specialty=Specialty.IP_DRG, status=BatchStatus.OPEN,
              created_by="t", charts_per_coder=1, is_direct_assignment=False,
              use_weighted=True, use_dpo=False, force_closed=False)
    db.add_all([c, b]); db.commit()
    db.execute(text("""INSERT INTO practice_sessions
        (batch_id, coder_name, specialty, token, chart_ids, status, show_results_to_coder, submitted_at)
        VALUES (:b,'Asha','IP-DRG',:t,:ci,:st,TRUE,:sa)"""),
        {"b": b.id, "t": token, "ci": json.dumps([c.id]), "st": status, "sa": submitted_at})
    db.commit()
    return db.execute(text("SELECT id FROM practice_sessions WHERE token=:t"), {"t": token}).scalar()


def test_practicelab_code_opens_within_window(client, db):
    _practice(db, "submitted", datetime.utcnow() - timedelta(days=1), "PRC-VIEW0001")
    r = client.get("/practicelab/practice-sessions/by-token/PRC-VIEW0001")
    assert r.status_code == 200 and r.json()["status"] == "submitted"


def test_practicelab_code_ends_after_window(client, db):
    sid = _practice(db, "submitted", datetime.utcnow() - timedelta(days=VIEW_DAYS, hours=1), "PRC-VIEW0002")
    r = client.get("/practicelab/practice-sessions/by-token/PRC-VIEW0002")
    assert r.status_code == 410 and r.json()["detail"] == ENDED
    ex = client.get("/practicelab/practice-sessions/by-token/PRC-VIEW0002/review/export")
    assert ex.status_code == 410
    # Reissue does not restart the window: it keys on the submission, not the code.
    new = client.post(f"/practicelab/practice-sessions/{sid}/reissue", json={"reissued_by": "T"}).json()["token"]
    assert client.get(f"/practicelab/practice-sessions/by-token/{new}").status_code == 410


def test_practicelab_unsubmitted_code_is_unaffected(client, db):
    _practice(db, "in_progress", None, "PRC-VIEW0003")
    assert client.get("/practicelab/practice-sessions/by-token/PRC-VIEW0003").status_code == 200


def test_auditor_code_ends_after_window(client, db):
    chart = _audit_chart(db, 83)
    opened = _audit_batch(client, [chart.id], clean_share=0)
    sess = db.query(AuditSession).filter(AuditSession.id == opened["session_id"]).one()
    token = sess.token
    # Unsubmitted: opens.
    assert client.get(f"/auditor/sessions/by-token/{token}").status_code == 200
    sess.status = "submitted"
    sess.submitted_at = datetime.now(timezone.utc) - timedelta(days=1)
    db.commit()
    assert client.get(f"/auditor/sessions/by-token/{token}").status_code == 200
    sess.submitted_at = datetime.now(timezone.utc) - timedelta(days=VIEW_DAYS, hours=1)
    db.commit()
    r = client.get(f"/auditor/sessions/by-token/{token}")
    assert r.status_code == 410 and r.json()["detail"] == ENDED
    assert client.get(f"/auditor/sessions/by-token/{token}/review/export").status_code == 410
    # The trainer's own view of the same session is untouched.
    assert client.get(f"/auditor/batches/{opened['batch_id']}").status_code == 200
