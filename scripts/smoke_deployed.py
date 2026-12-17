"""
Prove the DEPLOYED app works, by making it do the thing it is for.

Every other check in this repo runs against local code. The gap between "the
code is correct" and "the running service works" is where this project has
actually been hurt: an E/M answer key upload returned 500 in production against
a codebase whose 2,510 tests were green, because the deployed DATABASE had a
table the tests never saw.

    python scripts/smoke_deployed.py --base https://chart-viewer-api-rxrd.onrender.com
    python scripts/smoke_deployed.py --base ... --write --passphrase "..."

The base is the API service's own URL, which is NOT the one in the handover
document — that host now serves something else and answers in HTML. If this
script reports HTML, the base is wrong rather than the service being down.

**Reads alone are not enough, and this is the point.** Most of this codebase
degrades to silence rather than erroring — a code description that cannot be
fetched renders as nothing, which is indistinguishable from a working screen
with nothing to say. Writes are where a broken deployment announces itself.
So --write performs one real write per module and removes it again.

Exits non-zero on any failure, so it can gate or alarm after a deploy.
"""
import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

TIMEOUT = 45


def call(base, path, method="GET", body=None, headers=None):
    url = base.rstrip("/") + path
    data = None
    hdrs = {"Accept": "application/json"}
    hdrs.update(headers or {})
    if body is not None:
        data = json.dumps(body).encode()
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            raw = r.read().decode("utf-8", "replace")
            try:
                return r.status, json.loads(raw)
            except ValueError:
                return r.status, raw
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        return e.code, raw
    except Exception as e:                      # DNS, TLS, timeout, refused
        return 0, str(e)



def _detail(body):
    """FastAPI's "detail", whether the body arrived parsed or as raw error text."""
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except ValueError:
            return body
    return body.get("detail", "") if isinstance(body, dict) else str(body)

class Smoke:
    def __init__(self, base):
        self.base = base
        self.failures = []
        self.checked = 0

    def expect(self, label, ok, detail=""):
        self.checked += 1
        if ok:
            print("  ok   %s" % label)
        else:
            print("  FAIL %s — %s" % (label, detail))
            self.failures.append(label)

    def get_ok(self, label, path, want=200):
        code, body = call(self.base, path)
        self.expect(label, code == want,
                    "got %s %s" % (code, str(body)[:160]))
        return body

    def get_reachable(self, label, path):
        """
        A route behind the trainer passphrase.

        200 and 403 are both passes, and 403 is arguably the better one: it
        proves the service is alive AND that the gate in front of it is doing
        its job. What matters here is that the request reached the application
        — a 500 or a connection failure is the thing being watched for.
        """
        code, body = call(self.base, path)
        self.expect(label, code in (200, 403),
                    "got %s %s" % (code, str(body)[:160]))
        return body


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True, help="API base URL")
    ap.add_argument("--write", action="store_true",
                    help="perform one real write per module, then undo it")
    ap.add_argument("--passphrase", default="",
                    help="MASTER_ADMIN_PASSPHRASE, for the write checks")
    ap.add_argument("--session", type=int, default=0,
                    help="a SUBMITTED practice session id; checks its review "
                         "and Excel export (CR-001)")
    args = ap.parse_args()

    s = Smoke(args.base)

    print("\nreachable and serving its own schema")
    code, probe = call(s.base, "/openapi.json")
    if isinstance(probe, str) and probe.lstrip()[:9].lower().startswith("<!doctype"):
        # FastAPI answers a missing route with JSON. HTML means something else
        # is on this host — a static site, or a proxy that never reaches the
        # API — and every check below would fail for that one reason.
        print("  FAIL %s does not appear to be the API." % s.base)
        print("       It returned HTML, and FastAPI returns JSON even for 404.")
        print("       Use the API service's own URL (the value of VITE_API_URL")
        print("       in the frontend's Render environment).")
        return 1

    body = s.get_ok("openapi.json", "/openapi.json")
    routes = len((body or {}).get("paths", {})) if isinstance(body, dict) else 0
    s.expect("route table is populated", routes > 100, "%d paths" % routes)

    print("\nwhat is actually running")
    code, health = call(s.base, "/health")
    s.expect("health", code == 200 and isinstance(health, dict),
             "got %s %s" % (code, str(health)[:120]))
    if isinstance(health, dict):
        py = health.get("python", "?")
        db = health.get("database", "?")
        print("       python %s · database %s" % (py, db))
        # The pin exists so that production runs the interpreter this code was
        # tested on. Nobody noticed 3.14 until a stack trace gave it away.
        s.expect("running the pinned Python (3.11)", py.startswith("3.11"),
                 "running %s — check PYTHON_VERSION on the service" % py)
        s.expect("talking to PostgreSQL", db == "postgresql",
                 "database reports %s" % db)

    print("\nread paths, one per module")
    s.get_ok("charts",              "/charts/stats")
    s.get_ok("practicelab batches", "/practicelab/batches?page=1&page_size=1")
    s.get_reachable("assessment questions (passphrase-gated)",
                    "/assessment/questions?page=1&page_size=1")
    s.get_ok("auditor batches",     "/auditor/batches?page=1&page_size=1")
    s.get_ok("E/M answer keys",     "/practicelab/em/answer-key/list")
    status = s.get_ok("code sets",  "/codes/status")

    # Not a failure — an environment where the ingest was never run is legal.
    # It IS worth saying out loud, because everything reading it degrades to
    # silence and looks identical to a working environment with no data.
    if isinstance(status, dict):
        loaded = status.get("systems") or status.get("systems_loaded") or {}
        if isinstance(loaded, dict) and not all(loaded.values()):
            print("  note code sets are not fully loaded: %s" % loaded)

    print("\ndescriptions actually resolve")
    code, body = call(s.base, "/codes/describe?codes=J189&section=SDx")
    got = (body or {}).get("descriptions", {}) if isinstance(body, dict) else {}
    s.expect("J18.9 has a description", code == 200 and bool(got.get("J189")),
             "got %s %s" % (code, str(body)[:160]))

    print("\npractice review and export (CR-001)")
    if args.session:
        _review_checks(s, args.session)
    else:
        # Not a failure: a fresh environment may hold no submitted session.
        # Named, so a reader does not mistake silence for a pass.
        print("  note skipped — pass --session <id of a submitted practice session>")

    _december_checks(s)

    if args.write:
        print("\nWRITES — the half that reads cannot cover")
        if not args.passphrase:
            s.expect("passphrase supplied for write checks", False,
                     "--write needs --passphrase")
        else:
            _write_checks(s, args.passphrase)

    print("\n%d checks, %d failed" % (s.checked, len(s.failures)))
    if s.failures:
        print("FAILED: %s" % ", ".join(s.failures))
        return 1
    print("PASS")
    return 0



def _app_404(s, label, path, says):
    """
    A route that answers a made-up id with its OWN not-found message.

    A route that was never deployed also answers 404, but with FastAPI's bare
    "Not Found" — so the message, not the status, is what proves it is there.
    """
    code, body = call(s.base, path)
    detail = body.get("detail", "") if isinstance(body, dict) else str(body)
    s.expect(label, code == 404 and says in detail,
             "got %s %s" % (code, str(body)[:160]))


def _december_checks(s):
    """
    CR-005-Dec to CR-025-Dec, mostly with no data needed: id 0 never exists. The
    session-event and join reads query the two NEW tables, so a 500 here means
    session_events or join_windows was not created.
    """
    print("\nDecember CRs (no data needed)")
    _app_404(s, "CR-005-Dec question summary route", "/assessment/0/question-summary",
             "Assessment not found")
    for mod, path in (("practicelab", "/practicelab/batches/0/session-events"),
                      ("auditor", "/auditor/batches/0/session-events"),
                      ("assessment", "/assessment/0/session-events")):
        code, body = call(s.base, path)
        s.expect("CR-007-Dec %s access activity (session_events table)" % mod,
                 code == 200 and isinstance(body, dict) and "events" in body,
                 "got %s %s" % (code, str(body)[:160]))
    code, body = call(s.base, "/joining/manage/practicelab/0")
    s.expect("CR-008-Dec joining status (join_windows table)",
             code == 200 and isinstance(body, dict) and body.get("open") is False,
             "got %s %s" % (code, str(body)[:160]))
    _app_404(s, "CR-008-Dec join link refuses an unknown link", "/joining/ZZZZZZZZ",
             "join link is not valid")
    _app_404(s, "CR-009-Dec batch TNI workbook route",
             "/assessment/analytics/batch-tni.xlsx?batch_name=__smoke_no_such_batch__",
             "Batch not found")

    # CR-012-Dec: a specialty nobody uses empties the window rather than being
    # ignored, and the whole-paper figures come back empty.
    code, body = call(s.base, "/assessment/analytics/overview?specialty=__smoke_none__")
    s.expect("CR-012-Dec overview honours specialty",
             code == 200 and isinstance(body, dict) and body.get("specialty") == "__smoke_none__"
             and body.get("overall_pass_rate") is None and body.get("total_sessions") == 0,
             "got %s %s" % (code, str(body)[:160]))
    code, body = call(s.base, "/assessment/analytics/by-batch?specialty=__smoke_none__")
    s.expect("CR-012-Dec batch list honours specialty",
             code == 200 and isinstance(body, dict) and body.get("batches") == []
             and body.get("specialty") == "__smoke_none__",
             "got %s %s" % (code, str(body)[:160]))

    # CR-011-Dec: needs one batch to read; skipped when there is none.
    code, body = call(s.base, "/assessment/analytics/by-batch")
    batches = (body or {}).get("batches") if isinstance(body, dict) else None
    if code == 200 and batches:
        b = batches[0]
        q = "batch_name=%s" % urllib.parse.quote(b["batch_name"])
        if b.get("batch_key"):
            q += "&batch_key=%s" % urllib.parse.quote(b["batch_key"])
        code, d = call(s.base, "/assessment/analytics/batch-drill?" + q)
        summ = ((d or {}).get("tni") or {}).get("summary") if isinstance(d, dict) else None
        topics = ((d or {}).get("tni") or {}).get("topics") or [] if isinstance(d, dict) else []
        s.expect("CR-011-Dec TNI tags limited data instead of withholding a band",
                 code == 200 and isinstance(summ, dict) and "limited" in summ and "low_evidence" not in summ
                 and all(t.get("band") != "low_evidence" and "limited" in t for t in topics),
                 "got %s %s" % (code, str(summ)[:160]))
    else:
        print("  - CR-011-Dec TNI check skipped: no assessment batch to read")

    # CR-013-Dec: deleting sessions needs the passphrase. Id 0 has no sessions,
    # so even an old deployment deletes nothing here — it answers 200, where
    # the gated route refuses with 403 before looking.
    code, body = call(s.base, "/assessment/0/sessions", method="DELETE")
    s.expect("CR-013-Dec deleting sessions needs the passphrase", code == 403,
             "got %s %s" % (code, str(body)[:160]))

    # CR-014-Dec: the inpatient extra-code setting exists (two new columns),
    # and the re-score PREVIEW answers. A preview writes nothing.
    code, body = call(s.base, "/practicelab/config/scoring")
    ip = (body or {}).get("IP") if isinstance(body, dict) else None
    s.expect("CR-014-Dec inpatient extra-code setting",
             code == 200 and isinstance(ip, dict) and "extra_code_points" in ip and "extra_code_cap" in ip,
             "got %s %s" % (code, str(ip)[:160]))
    for cr, scope in (("CR-014-Dec", "ip"), ("CR-016-Dec", "em"), ("CR-021-Dec", "op")):
        code, body = call(s.base, "/practicelab/config/scoring/rescore-%s" % scope, method="POST",
                          body={"include_closed": False, "apply": False})
        s.expect("%s re-score preview (%s) writes nothing" % (cr, scope.upper()),
                 code == 200 and isinstance(body, dict) and body.get("applied") is False
                 and "batches" in body,
                 "got %s %s" % (code, str(body)[:160]))
    for cr, scope in (("CR-014-Dec", "ip"), ("CR-021-Dec", "op")):
        code, body = call(s.base, "/practicelab/config/scoring/rescore-%s" % scope, method="POST",
                          body={"include_closed": False, "apply": True, "passphrase": ""})
        s.expect("%s applying a re-score (%s) needs the passphrase" % (cr, scope.upper()),
                 code == 403, "got %s %s" % (code, str(body)[:160]))

    # CR-017-Dec: every batch carries the trainer DPO switch (batches.dpo_reports).
    code, body = call(s.base, "/practicelab/batches?limit=1")
    rows = body if isinstance(body, list) else (body or {}).get("batches") if isinstance(body, dict) else None
    if code == 200 and rows:
        s.expect("CR-017-Dec batch carries the DPO report switch", "dpo_reports" in rows[0],
                 "got %s" % str(rows[0])[:160])
    else:
        print("  - CR-017-Dec DPO switch check skipped: no PracticeLab batch to read")

    # CR-020-Dec: Reactivate answers a made-up id with its own message.
    code, body = call(s.base, "/assessment/sessions/0/reactivate", method="POST",
                      body={"reactivated_by": "smoke"})
    detail = body.get("detail", "") if isinstance(body, dict) else str(body)
    s.expect("CR-020-Dec reactivate route", code == 404 and "Assessment session not found" in detail,
             "got %s %s" % (code, str(body)[:160]))

    # CR-023-Dec / CR-024-Dec: Release and Withdraw exist in all three modules.
    # A made-up id is refused with the route's own 404, so nothing is written.
    for cr, path, own in (
            ("CR-023-Dec", "/assessment/0/%s-results", None),
            ("CR-024-Dec", "/practicelab/practice-sessions/batch/0/%s-results", "Batch not found"),
            ("CR-024-Dec", "/auditor/batches/0/%s-results", None)):
        for verb in ("release", "withdraw"):
            code, body = call(s.base, path % verb, method="POST", body={"trainer_name": "smoke"})
            detail = _detail(body)
            s.expect("%s %s route (%s)" % (cr, verb, path.split("/")[1]),
                     code == 404 and detail != "Not Found" and (own is None or own in detail),
                     "got %s %s" % (code, str(body)[:160]))

    # CR-025-Dec: no results workbook by access code. The old routes also
    # answered 404 for an unknown code, but with their own message; a removed
    # route answers FastAPI's plain "Not Found".
    for path in ("/practicelab/practice-sessions/by-token/SMOKE-NONE/review/export",
                 "/auditor/sessions/by-token/SMOKE-NONE/review/export"):
        code, body = call(s.base, path)
        detail = _detail(body)
        s.expect("CR-025-Dec person's workbook route removed (%s)" % path.split("/")[1],
                 code == 404 and detail == "Not Found", "got %s %s" % (code, str(body)[:160]))


REVIEW_STATUSES = {"correct", "wrong", "missed", "extra", "different", "order", "info"}


def _review_checks(s, session_id):
    """
    The post-submit review carries every line, right and wrong, per chart —
    and E/M explains its reasoning points. Shape only: which codes are right
    depends on the environment's data, the structure does not.
    """
    body = s.get_ok("session review", "/practicelab/practice-sessions/%d/review" % session_id)
    charts = (body or {}).get("charts") if isinstance(body, dict) else None
    s.expect("review lists charts", bool(charts), "no charts in %s" % str(body)[:120])
    for c in charts or []:
        rv = c.get("review") or {}
        secs = rv.get("sections")
        label = "chart %s carries a classified review" % c.get("chart_number")
        bad = [r.get("status") for sec in (secs or []) for r in sec.get("rows", [])
               if r.get("status") not in REVIEW_STATUSES]
        s.expect(label, isinstance(secs, list) and bool(secs) and not bad
                 and set(rv.get("summary", {})) >= {"correct", "missed", "extra", "different"},
                 "sections=%s bad statuses=%s" % (str(secs)[:80], bad[:3]))
        mdm = [sec for sec in (secs or []) if sec.get("key") in ("copa", "dr", "risk")]
        if mdm:
            s.expect("chart %s explains its MDM points" % c.get("chart_number"),
                     all("Matched" in (sec.get("note") or "") or "no elements" in (sec.get("note") or "")
                         or "not earned" in (sec.get("note") or "") for sec in mdm),
                     "notes: %s" % [sec.get("note") for sec in mdm])
    code, raw = call(s.base, "/practicelab/practice-sessions/%d/review/export" % session_id)
    s.expect("review export is an .xlsx", code == 200 and isinstance(raw, str) and raw.startswith("PK"),
             "got %s %s" % (code, str(raw)[:80]))

def _write_checks(s, passphrase):
    """
    One real write, on the table whose failure started all this.

    Uses a chart that already exists rather than creating one: the goal is to
    prove the write path works, not to leave scaffolding behind if the run dies
    halfway.
    """
    # /charts/search, not /charts — the latter is not a route, and asking for
    # it 404s. The 404 arrived as "no charts here", so the write half silently
    # skipped and the run still printed PASS: the script had acquired the exact
    # failure mode it was written to catch.
    code, charts = call(s.base, "/charts/search?page=1&page_size=1&specialty=E%2FM")
    if code != 200 or not isinstance(charts, dict):
        s.expect("can list E/M charts to write against", False,
                 "got %s %s" % (code, str(charts)[:160]))
        return
    # The list arrives under `results`, beside a `total` for the whole filtered
    # set. Reading `items` found nothing and looked like an empty environment.
    items = charts.get("results") or []
    if not items:
        # Legal — a fresh environment has no charts. But --write was asked for
        # and has not happened, so the run must not report PASS: an alarm that
        # goes green without checking is worse than no alarm.
        s.expect("an E/M chart exists to write against", False,
                 "none found, so the write path was NOT verified")
        return
    chart_id = items[0]["id"]

    payload = {"chart_id": chart_id, "em_code": "99213",
               "copa_level": "Moderate", "dr_level": "Moderate",
               "risk_level": "Moderate", "dx_codes": ["J18.9"],
               "procedure_cpts": [], "entered_by": "__smoke__",
               "passphrase": passphrase}
    code, body = call(s.base, "/practicelab/em/answer-key", "POST", payload)
    s.expect("E/M answer key can be written", code in (200, 201),
             "got %s %s" % (code, str(body)[:200]))

    if code in (200, 201):
        # In a header, not the query string. This was the last caller in the
        # project still writing the shared credential into server access logs,
        # months after the app itself stopped.
        code, body = call(
            s.base, "/practicelab/em/answer-key/%d" % chart_id, "DELETE",
            headers={"X-Admin-Passphrase": passphrase})
        s.expect("and removed again", code in (200, 204),
                 "LEFT A ROW BEHIND: %s %s" % (code, str(body)[:160]))


if __name__ == "__main__":
    raise SystemExit(main())
