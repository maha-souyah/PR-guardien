#!/usr/bin/env python3
"""
Sends a GitHub-like `pull_request` webhook to the n8n workflow, signed like GitHub does
(X-Hub-Signature-256 = HMAC-SHA256 of the raw body with the webhook secret).

    python3 n8n/send_test_event.py --pr 7                     # bad PR of the mock repository
    python3 n8n/send_test_event.py --pr 8 --secret my-secret  # good PR
    python3 n8n/send_test_event.py --event ping               # connectivity test

Use it with tests/e2e/mock_services.py (fake GitHub + Gemini), or against a real repository with
--owner/--repo/--pr/--branch/... (the workflow then calls the real GitHub API).
"""
import argparse
import hashlib
import hmac
import json
import sys
import urllib.error
import urllib.request

SCENARIOS = {
    7: {"branch": "quick-changes", "title": "update", "body": ""},
    8: {"branch": "feat/add-discount", "title": "feat(cart): add percentage discount",
        "body": "## Summary\nAdds `apply_discount(total, percent)` so the checkout can apply promo codes.\n\n"
                "## How to test\nRun `pytest tests/test_cart.py`.\n\n## Related issue\nCloses #42\n"},
}


def build_payload(action="opened", owner="demo-org", repo="shop", pr=7, branch=None, base="main",
                  sha=None, title=None, body=None) -> dict:
    sc = SCENARIOS.get(pr, {"branch": "feat/example", "title": "feat: example", "body": ""})
    return {
        "action": action,
        "number": pr,
        "repository": {"name": repo, "full_name": f"{owner}/{repo}", "owner": {"login": owner}},
        "pull_request": {
            "number": pr,
            "title": title if title is not None else sc["title"],
            "body": body if body is not None else sc["body"],
            "user": {"login": "contributor"},
            "html_url": f"https://github.com/{owner}/{repo}/pull/{pr}",
            "head": {"ref": branch or sc["branch"], "sha": sha or (("a7" if pr == 7 else "b8") * 20)},
            "base": {"ref": base},
        },
    }


def post(url: str, payload: dict, event: str = "pull_request", secret: str = "") -> tuple[int, str]:
    """POST the payload like GitHub does; returns (HTTP status, response text)."""
    raw = json.dumps(payload).encode()
    headers = {"Content-Type": "application/json", "X-GitHub-Event": event,
               "X-GitHub-Delivery": "00000000-0000-0000-0000-000000000000", "User-Agent": "GitHub-Hookshot/test"}
    if secret:
        headers["X-Hub-Signature-256"] = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    req = urllib.request.Request(url, data=raw, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=600) as res:
            return res.status, res.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def main() -> int:
    ap = argparse.ArgumentParser(description="Send a signed pull_request webhook to n8n.")
    ap.add_argument("--url", default="http://localhost:5678/webhook/pr-guardian", help="n8n production webhook URL")
    ap.add_argument("--secret", default="", help="webhook secret (same value as in the Settings node)")
    ap.add_argument("--event", default="pull_request", help="X-GitHub-Event header (pull_request, ping, push...)")
    ap.add_argument("--action", default="opened")
    ap.add_argument("--owner", default="demo-org")
    ap.add_argument("--repo", default="shop")
    ap.add_argument("--pr", type=int, default=7)
    ap.add_argument("--branch")
    ap.add_argument("--base", default="main")
    ap.add_argument("--sha", help="head commit SHA (default: fake SHA of the mock scenario)")
    ap.add_argument("--title")
    ap.add_argument("--body")
    args = ap.parse_args()

    payload = build_payload(args.action, args.owner, args.repo, args.pr, args.branch, args.base,
                            args.sha, args.title, args.body)
    try:
        status, text = post(args.url, payload, args.event, args.secret)
    except urllib.error.URLError as e:
        print(f"Cannot reach {args.url}: {e.reason}. Is n8n running and the workflow published?", file=sys.stderr)
        return 2
    print(f"HTTP {status}")
    try:
        data = json.loads(text)
        findings = data.pop("findings", None)
        print(json.dumps(data, indent=2, ensure_ascii=False))
        for f in findings or []:
            print(f"  [{f['severity']:7}] {f['rule']}: {f['message']}" + (f"  ({f['file']})" if f.get("file") else ""))
    except json.JSONDecodeError:
        print(text)
    return 0 if status < 400 else 1


if __name__ == "__main__":
    sys.exit(main())
