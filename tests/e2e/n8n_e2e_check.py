#!/usr/bin/env python3
"""
Assertions of the n8n end-to-end test (called by tests/e2e/n8n_e2e.sh, which starts everything).
Sends signed webhooks to the workflow and checks the answer AND what was sent to GitHub/Gemini
(read from tests/e2e/mock_calls.jsonl, written by tests/e2e/mock_services.py).
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "n8n"))
from send_test_event import build_payload, post  # noqa: E402

LOG = Path(__file__).resolve().parent / "mock_calls.jsonl"
DOWN = Path(__file__).resolve().parent / ".gemini_down"
QUOTA = Path(__file__).resolve().parent / ".quota_exhausted"
failures: list[str] = []


def calls() -> list[dict]:
    return [json.loads(l) for l in LOG.read_text().splitlines() if l.strip()]


def check(name: str, condition: bool, detail: str = "") -> None:
    print(f"  {'✓' if condition else '✗'} {name}" + (f"  ({detail})" if detail and not condition else ""))
    if not condition:
        failures.append(name)


def scenario(title: str, url: str, secret: str, event="pull_request", wait=True, **payload_args):
    """Send one webhook; for accepted events, wait until the workflow has posted its comment."""
    print(f"\n{title}")
    LOG.write_text("")
    status, text = post(url, build_payload(**payload_args), event, secret)
    try:
        res = json.loads(text)
    except json.JSONDecodeError:
        res = {"raw": text}
    if wait and status == 202 and res.get("status") == "accepted":
        deadline = time.time() + 120
        while time.time() < deadline and not comment_call(calls()):
            time.sleep(0.5)
    return status, res, calls()


def comment_call(log):
    return next((c for c in log if c.get("method") in ("POST", "PATCH") and "comments" in c.get("path", "")), None)


def status_call(log):
    return next((c for c in log if c.get("path", "").startswith("/repos/demo-org/shop/statuses/")), None)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--secret", required=True)
    a = ap.parse_args()

    status, res, log = scenario("1. PR that breaks the guidelines (#7)", a.url, a.secret, pr=7)
    check("webhook acknowledged at once (HTTP 202)", status == 202 and res.get("status") == "accepted", str(res)[:200])
    st, cm = status_call(log), comment_call(log)
    check("commit status 'failure' sent", bool(st) and st["body"]["state"] == "failure", str(st)[:200])
    check("PR comment created", bool(cm) and cm["method"] == "POST" and cm["path"].endswith("/issues/7/comments"))
    body = cm["body"]["body"] if cm else ""
    for rule in ("branch-name", "commit-message", "pr-title", "tests", "secret", "forbidden-file"):
        check(f"rule error '{rule}' in the report", f"| ❌ | {rule} |" in body)
    check("AI findings shown as advisory warnings", "| ⚠️ | ai:3.2 Naming |" in body)
    check("Gemini called with a JSON schema (structured output)", any(isinstance(c.get("gemini_request"), dict)
          and c["gemini_request"]["generationConfig"]["responseMimeType"] == "application/json" for c in log))

    status, res, log = scenario("2. New push on the same PR (synchronize)", a.url, a.secret, pr=7, action="synchronize")
    cm = comment_call(log)
    check("existing comment updated, not duplicated", bool(cm) and cm["method"] == "PATCH", str(cm)[:200])

    status, res, log = scenario("3. PR that follows the guidelines (#8)", a.url, a.secret, pr=8)
    st, cm = status_call(log), comment_call(log)
    check("commit status 'success' sent", bool(st) and st["body"]["state"] == "success", str(st)[:200])
    check("report says 'Ready for review' with 0 errors", bool(cm) and "✅ Ready for review - 0 error(s)" in cm["body"]["body"])

    QUOTA.touch()
    try:
        status, res, log = scenario("4. Free quota of the main Gemini model exhausted (HTTP 429)", a.url, a.secret,
                                    pr=7, action="edited")
    finally:
        QUOTA.unlink(missing_ok=True)
    models = [c["gemini_request"]["model"] for c in log if isinstance(c.get("gemini_request"), dict)]
    cm = comment_call(log)
    check("fallback model answered", any("lite" in m for m in models), str(models))
    check("AI findings still in the report, marked 'fallback model'",
          bool(cm) and "| ⚠️ | ai:3.2 Naming |" in cm["body"]["body"] and "fallback model" in cm["body"]["body"])

    DOWN.touch()
    try:
        status, res, log = scenario("5. Gemini API unavailable on every model (HTTP 503)", a.url, a.secret, pr=7,
                                    action="edited")
    finally:
        DOWN.unlink(missing_ok=True)
    st, cm = status_call(log), comment_call(log)
    check("rule checks still produce a verdict", bool(st) and st["body"]["state"] == "failure")
    check("AI unavailability reported in the comment", bool(cm) and "AI review unavailable (HTTP 503" in cm["body"]["body"])

    status, res, _ = scenario("6. Forged request (wrong signature)", a.url, "not-the-secret", pr=8)
    check("rejected with HTTP 401", status == 401)
    status, res, log = scenario("7. Other GitHub event (push)", a.url, a.secret, event="push", pr=8)
    check("ignored with HTTP 202 'ignored', GitHub not called", status == 202 and res.get("status") == "ignored" and not log)
    status, res, _ = scenario("8. GitHub 'ping' when the webhook is created", a.url, a.secret, event="ping", pr=8)
    check("answered with HTTP 200", status == 200)

    print(f"\n{'ALL CHECKS PASSED' if not failures else f'{len(failures)} CHECK(S) FAILED'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
