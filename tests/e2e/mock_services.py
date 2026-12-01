#!/usr/bin/env python3
"""
Offline stand-in for the GitHub REST API and the Gemini API (generateContent), to test the
n8n workflow (and the CLI's AI path) end to end WITHOUT real tokens or a public URL.

    python3 tests/e2e/mock_services.py --port 8787

It serves two pull requests of a fake repository `demo-org/shop`:
    #7  branch `quick-changes`       - breaks many guidelines
    #8  branch `feat/add-discount`   - follows the guidelines
Every call it receives is appended to tests/e2e/mock_calls.jsonl, so you can see exactly what
the workflow sent (commit status, PR comment, Gemini request...).

Failure drills (create the file to turn the drill on, delete it to turn it off):
    tests/e2e/.quota_exhausted   every model except the "-lite" one answers 429 RESOURCE_EXHAUSTED
                                 (free quota used up) -> the fallback model must take over
    tests/e2e/.gemini_down       every model answers 503 -> the rule checks must still give a verdict

The Gemini answers are canned and prefixed with [MOCK]: this server checks the SHAPE of the
request (API key header, schema-constrained JSON output), not the intelligence of the review.
Point n8n's Settings node (github_api / gemini_api) or GEMINI_BASE_URL at it.
"""
import argparse
import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]                      # pr-guardian/
sys.path.insert(0, str(ROOT))
import pr_guard  # noqa: E402

LOG = HERE / "mock_calls.jsonl"
SHA = {7: "a7" * 20, 8: "b8" * 20}


def patch(lines):
    return "@@ -0,0 +1,%d @@\n" % len(lines) + "\n".join("+" + l for l in lines)


PRS = {
    7: {
        "commits": [
            {"sha": "c7a" + "0" * 37, "parents": [{}], "commit": {"message": "WIP stuff"}},
            {"sha": "c7b" + "0" * 37, "parents": [{}],
             "commit": {"message": "Fixed things and more things and other things that needed to be fixed today"}},
        ],
        "files": [
            {"filename": "src/cart.py", "status": "modified", "additions": 8, "deletions": 0,
             "patch": "@@ -5,0 +6,8 @@\n+\n+def d(t, p):\n+    print(\"debug\", t, p)\n+    # TODO handle negative values\n"
                      "+    try:\n+        return t - t * p / 100\n+    except:\n+        return t"},
            {"filename": "src/settings.py", "status": "added", "additions": 1, "deletions": 0,
             "patch": patch(['API_KEY = "AIzaSyFAKE-demo-key-0000000000000000000"'])},
            {"filename": ".env", "status": "added", "additions": 1, "deletions": 0, "patch": patch(["SECRET=hunter2"])},
        ],
    },
    8: {
        "commits": [{"sha": "c8a" + "0" * 37, "parents": [{}], "commit": {"message": "feat(cart): add percentage discount"}}],
        "files": [
            {"filename": "src/cart.py", "status": "modified", "additions": 7, "deletions": 0,
             "patch": "@@ -5,0 +6,7 @@\n+\n+\n+def apply_discount(total: float, percent: float) -> float:\n"
                      "+    \"\"\"Return the total after applying a percentage discount (0-100).\"\"\"\n"
                      "+    if not 0 <= percent <= 100:\n+        raise ValueError(\"percent must be between 0 and 100\")\n"
                      "+    return round(total * (1 - percent / 100), 2)"},
            {"filename": "tests/test_cart.py", "status": "modified", "additions": 5, "deletions": 0,
             "patch": "@@ -4,0 +5,5 @@\n+\n+\n+def test_apply_discount():\n+    from src.cart import apply_discount\n"
                      "+    assert apply_discount(100, 20) == 80.0"},
            {"filename": "CHANGELOG.md", "status": "modified", "additions": 1, "deletions": 0,
             "patch": "@@ -3,0 +4 @@\n+- Added `apply_discount()` to the cart."},
        ],
    },
}
COMMENTS: dict[int, list] = {7: [], 8: []}


def mock_review(prompt: str) -> dict:
    findings = []
    if "def d(t, p)" in prompt:
        findings.append({"guideline": "3.2 Naming", "severity": "error", "file": "src/cart.py:7",
                         "message": "[MOCK] Function `d` and parameters `t`, `p` are one-letter names.",
                         "suggestion": "Rename to `apply_discount(total, percent)`."})
        findings.append({"guideline": "3.3 Docstrings", "severity": "warning", "file": "src/cart.py:7",
                         "message": "[MOCK] Public function `d` has no docstring.",
                         "suggestion": "Add a docstring explaining what the function returns."})
    summary = ("[MOCK] The change adds a discount helper but breaks naming and documentation rules."
               if findings else "[MOCK] Adds a tested discount helper; the change follows the guidelines.")
    return {"summary": summary, "findings": findings, "suggested_description": "## Summary\n[MOCK]\n"}


def mock_init(prompt: str) -> dict:
    m = re.search(r"<guidelines>\n(.*?)\n</guidelines>", prompt, re.S)
    settings = pr_guard.heuristic_settings(m.group(1) if m else "")
    settings["ai_only_rules"] = ["[MOCK] naming and docstring rules are checked by the AI review"]
    return settings


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status, payload, ctype="application/json"):
        data = payload if isinstance(payload, bytes) else (
            payload.encode() if isinstance(payload, str) else json.dumps(payload).encode())
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _record(self, body):
        with LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"method": self.command, "path": self.path, "body": body}) + "\n")

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        try:
            return json.loads(raw or b"null")
        except json.JSONDecodeError:
            return raw.decode(errors="replace")

    def do_GET(self):
        self._route(None)

    def do_POST(self):
        self._route(self._body())

    def do_PATCH(self):
        self._route(self._body())

    def _route(self, body):
        path = urlparse(self.path).path
        self._record(body if not (isinstance(body, dict) and "contents" in body) else {"gemini_request": True})
        if m := re.match(r"^/v1beta/models/([\w.\-]+):generateContent$", path):
            return self._gemini(m.group(1), body)
        if not (self.headers.get("Authorization") or "").startswith(("Bearer ", "token ")):
            return self._send(401, {"message": "Requires authentication"})
        m = re.match(r"^/repos/demo-org/shop/(.+)$", path)
        if not m:
            return self._send(404, {"message": "Not Found"})
        rest = m.group(1)
        if mm := re.match(r"pulls/(\d+)/(commits|files)$", rest):
            pr = PRS.get(int(mm.group(1)))
            return self._send(200, pr[mm.group(2)]) if pr else self._send(404, {"message": "Not Found"})
        if mm := re.match(r"contents/(.+)$", rest):
            f = ROOT / mm.group(1)
            if mm.group(1) in ("CONTRIBUTING.md", ".prguard.toml") and f.exists():
                return self._send(200, f.read_text(encoding="utf-8"), "text/plain; charset=utf-8")
            return self._send(404, {"message": "Not Found"})
        if mm := re.match(r"statuses/(\w+)$", rest):
            return self._send(201, {"id": 1, "state": body["state"], "context": body["context"]})
        if mm := re.match(r"issues/(\d+)/comments$", rest):
            n = int(mm.group(1))
            if self.command == "GET":
                return self._send(200, COMMENTS.get(n, []))
            comment = {"id": 1000 + n, "body": body["body"],
                       "html_url": f"https://github.com/demo-org/shop/pull/{n}#issuecomment-{1000 + n}"}
            COMMENTS.setdefault(n, []).append(comment)
            return self._send(201, comment)
        if mm := re.match(r"issues/comments/(\d+)$", rest):
            for comments in COMMENTS.values():
                for c in comments:
                    if c["id"] == int(mm.group(1)):
                        c["body"] = body["body"]
                        return self._send(200, c)
            return self._send(404, {"message": "Not Found"})
        return self._send(404, {"message": "Not Found"})

    def _gemini(self, model, body):
        def error(code, status, message, details=None):
            return self._send(code, {"error": {"code": code, "message": message, "status": status, "details": details or []}})

        if not self.headers.get("x-goog-api-key"):
            return error(403, "PERMISSION_DENIED", "Method doesn't allow unregistered callers. Please use API Key.")
        if (HERE / ".gemini_down").exists():
            return error(503, "UNAVAILABLE", "The model is overloaded. Please try again later.")
        if (HERE / ".quota_exhausted").exists() and "lite" not in model:
            return error(429, "RESOURCE_EXHAUSTED", f"You exceeded your current quota for {model} (free tier).",
                         [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "1s"}])
        # Validate the request shape the real API expects, so a malformed request fails here too.
        problems = []
        if not isinstance(body, dict) or not body.get("contents"):
            problems.append("contents is required")
        else:
            gc = body.get("generationConfig") or {}
            if gc.get("responseMimeType") != "application/json" or not isinstance(gc.get("responseJsonSchema"), dict):
                problems.append("generationConfig.responseMimeType=application/json + responseJsonSchema expected")
        if problems:
            return error(400, "INVALID_ARGUMENT", "; ".join(problems))
        schema = body["generationConfig"]["responseJsonSchema"]
        prompt = body["contents"][0]["parts"][0]["text"]
        data = mock_review(prompt) if "findings" in schema.get("properties", {}) else mock_init(prompt)
        text = json.dumps(data)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"gemini_request": {"model": model, "generationConfig": body["generationConfig"],
                                                   "has_system": "systemInstruction" in body},
                                "prompt_chars": len(prompt)}) + "\n")
        return self._send(200, {
            "candidates": [{"content": {"role": "model", "parts": [{"text": text}]}, "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": len(prompt) // 4, "candidatesTokenCount": len(text) // 4},
            "modelVersion": model,
        })


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[1])
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--host", default="0.0.0.0")
    args = ap.parse_args()
    LOG.write_text("")
    print(f"Mock GitHub + Gemini APIs on http://{args.host}:{args.port} (calls logged to {LOG.relative_to(ROOT)})")
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()
