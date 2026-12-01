#!/usr/bin/env python3
"""
Builds the n8n workflow JSON (n8n/pr-guardian.workflow.json) from:
  - n8n/code/*.js             JavaScript of the Code nodes
  - prompts/review_prompt.md  the SAME prompt the Python CLI sends to Gemini
  - pr_guard.AI_SCHEMA        the SAME structured-output schema

So the CLI and the n8n workflow can never drift apart. Run it after editing any of those files:
    python3 n8n/build_workflow.py
Then import the JSON in n8n (Workflows -> Import from file).
"""
import json
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
import pr_guard  # noqa: E402

GITHUB_CRED = {"httpHeaderAuth": {"id": "PrgGitHubToken01", "name": "GitHub token (PR Guardian)"}}
GEMINI_CRED = {"httpHeaderAuth": {"id": "PrgGeminiApiKey1", "name": "Gemini API key (PR Guardian)"}}
P = "$('Parse PR event').first().json"          # expression prefix: data of the PR being checked
R = "$('Build report').first().json"
GH_HEADERS = [{"name": "Accept", "value": "application/vnd.github+json"},
              {"name": "X-GitHub-Api-Version", "value": "2022-11-28"}]


def nid(name: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "pr-guardian/" + name))


def code(file: str) -> str:
    js = (HERE / "code" / file).read_text(encoding="utf-8")
    return (js.replace("__REVIEW_PROMPT__", json.dumps((ROOT / "prompts" / "review_prompt.md").read_text(encoding="utf-8")))
              .replace("__AI_SCHEMA__", json.dumps(pr_guard.AI_SCHEMA))
              .replace("__REVIEW_SYSTEM__", json.dumps(pr_guard.REVIEW_SYSTEM)))


nodes: list[dict] = []


def node(name, type_, version, pos, params, **extra):
    nodes.append({"parameters": params, "id": nid(name), "name": name, "type": type_,
                  "typeVersion": version, "position": list(pos), **extra})


def github(name, pos, path, method="GET", body=None, raw=False, **extra):
    """HTTP Request node calling the GitHub REST API with the GitHub credential."""
    headers = [{"name": "Accept", "value": "application/vnd.github.raw+json"}, GH_HEADERS[1]] if raw else GH_HEADERS
    params = {"method": method, "url": f"={{{{ {P}.github_api }}}}{path}",
              "authentication": "genericCredentialType", "genericAuthType": "httpHeaderAuth",
              "sendHeaders": True, "headerParameters": {"parameters": headers}, "options": {}}
    if body:
        params.update({"sendBody": True, "specifyBody": "json", "jsonBody": body})
    if raw:
        params["options"] = {"response": {"response": {"responseFormat": "text", "outputPropertyName": "data"}}}
    node(name, "n8n-nodes-base.httpRequest", 4.2, pos, params, credentials=GITHUB_CRED, executeOnce=True, **extra)


def if_node(name, pos, expression):
    node(name, "n8n-nodes-base.if", 2.2, pos, {
        "conditions": {
            "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose", "version": 2},
            "conditions": [{"id": nid(name + "-cond"), "leftValue": expression, "rightValue": "",
                            "operator": {"type": "boolean", "operation": "true", "singleValue": True}}],
            "combinator": "and"},
        "looseTypeValidation": True, "options": {}})


def note(name, pos, size, text, color=7):
    node(name, "n8n-nodes-base.stickyNote", 1, pos, {"content": text, "width": size[0], "height": size[1], "color": color})


repo_path = f"/repos/{{{{ {P}.owner }}}}/{{{{ {P}.repo }}}}"

# ------------------------------------------------------------------ 1. Trigger
node("GitHub PR webhook", "n8n-nodes-base.webhook", 2, (0, 300),
     {"httpMethod": "POST", "path": "pr-guardian", "responseMode": "responseNode", "options": {"rawBody": True}},
     webhookId=nid("webhook"))

S = lambda name, value, t="string": {"id": nid("set-" + name), "name": name, "value": value, "type": t}  # noqa: E731
node("Settings", "n8n-nodes-base.set", 3.4, (220, 300), {
    "assignments": {"assignments": [
        S("github_api", "https://api.github.com"),
        S("gemini_api", pr_guard.GEMINI_API),
        S("ai_model", pr_guard.DEFAULT_CONFIG["ai"]["model"]),
        S("ai_fallback_model", pr_guard.DEFAULT_CONFIG["ai"]["fallback_models"][-1]),
        S("ai_enabled", True, "boolean"),
        S("ai_blocking", False, "boolean"),
        S("guidelines_path", "CONTRIBUTING.md"),
        S("config_path", ".prguard.toml"),
        S("max_diff_chars", 60000, "number"),
        S("webhook_secret", ""),
    ]},
    "includeOtherFields": True, "options": {"includeBinary": True}})

node("Parse PR event", "n8n-nodes-base.code", 2, (440, 300), {"jsCode": code("parse_event.js")})
if_node("Relevant PR event?", (660, 300), "={{ $json.relevant }}")
node("Respond: ignored", "n8n-nodes-base.respondToWebhook", 1.1, (880, 520), {
    "respondWith": "json", "responseBody": "={{ JSON.stringify({ status: 'ignored', reason: $json.reason }) }}",
    "options": {"responseCode": "={{ $json.status }}"}})

# GitHub cancels a webhook delivery after 10 s, while the AI review can take longer:
# acknowledge at once (202), then keep working - the result is published on the PR itself.
node("Respond: accepted", "n8n-nodes-base.respondToWebhook", 1.1, (880, 200), {
    "respondWith": "json",
    "responseBody": "={{ JSON.stringify({ status: 'accepted', pr: $json.number, sha: $json.sha, "
                    "message: 'Check started: the result is published as the PR Guardian status and PR comment.' }) }}",
    "options": {"responseCode": 202}})

# ------------------------------------------------------------------ 2. Collect data from GitHub
github("Get PR commits", (1100, 200), f"{repo_path}/pulls/{{{{ {P}.number }}}}/commits?per_page=100", alwaysOutputData=True)
github("Get PR files", (1320, 200), f"{repo_path}/pulls/{{{{ {P}.number }}}}/files?per_page=100", alwaysOutputData=True)
github("Get guidelines", (1540, 200), f"{repo_path}/contents/{{{{ {P}.guidelines_path }}}}?ref={{{{ {P}.base }}}}",
       raw=True, alwaysOutputData=True, onError="continueRegularOutput")
github("Get .prguard.toml", (1760, 200), f"{repo_path}/contents/{{{{ {P}.config_path }}}}?ref={{{{ {P}.base }}}}",
       raw=True, alwaysOutputData=True, onError="continueRegularOutput")

# ------------------------------------------------------------------ 3. Processing + AI
node("Rule checks", "n8n-nodes-base.code", 2, (1980, 200), {"jsCode": code("rule_checks.js")})
if_node("AI review enabled?", (2200, 200), "={{ $json.run_ai }}")


def gemini(name, pos, model_expr):
    """HTTP Request node: Gemini generateContent (free tier), JSON-schema constrained answer."""
    node(name, "n8n-nodes-base.httpRequest", 4.2, pos, {
        "method": "POST",
        "url": f"={{{{ $('Rule checks').first().json.gemini_api }}}}/models/{{{{ {model_expr} }}}}:generateContent",
        "authentication": "genericCredentialType", "genericAuthType": "httpHeaderAuth",
        "sendBody": True, "specifyBody": "json",
        "jsonBody": "={{ JSON.stringify($('Rule checks').first().json.ai_request) }}",
        "options": {"timeout": 120000}},
        credentials=GEMINI_CRED, onError="continueRegularOutput", retryOnFail=True, maxTries=2, waitBetweenTries=5000)


gemini("Gemini review", (2420, 100), "$('Rule checks').first().json.ai_model")
# Free tier: each model has its own quota. If the main model answers 429 (quota) / 5xx / 404, try the lite model.
if_node("Try fallback model?", (2640, 100),
        "={{ !!$json.error && /\\b(429|500|502|503|504|404)\\b|RESOURCE_EXHAUSTED/.test(JSON.stringify($json.error)) "
        "&& !!$('Rule checks').first().json.ai_fallback_model }}")
gemini("Gemini review (fallback model)", (2860, 0), "$('Rule checks').first().json.ai_fallback_model")
node("Build report", "n8n-nodes-base.code", 2, (3080, 200), {"jsCode": code("build_report.js")})

# ------------------------------------------------------------------ 4. External integrations (GitHub)
github("Set commit status", (3300, 200), f"{repo_path}/statuses/{{{{ {R}.sha }}}}", method="POST",
       body=f"={{{{ JSON.stringify({{ state: {R}.state, context: 'PR Guardian', description: {R}.description, target_url: {R}.html_url }}) }}}}")
github("Find previous report", (3520, 200), f"{repo_path}/issues/{{{{ {P}.number }}}}/comments?per_page=100",
       alwaysOutputData=True)
node("Prepare comment", "n8n-nodes-base.code", 2, (3740, 200), {"jsCode": code("prepare_comment.js")})
if_node("Report already posted?", (3960, 200), "={{ !!$json.comment_id }}")
github("Update PR comment", (4180, 100), f"{repo_path}/issues/comments/{{{{ $json.comment_id }}}}",
       method="PATCH", body="={{ JSON.stringify({ body: $json.markdown }) }}")
github("Create PR comment", (4180, 320), f"{repo_path}/issues/{{{{ $json.number }}}}/comments",
       method="POST", body="={{ JSON.stringify({ body: $json.markdown }) }}")

# ------------------------------------------------------------------ Documentation inside the canvas
note("Note: trigger", (-60, -120), (1100, 300),
     "## 1. Trigger\nGitHub sends a `pull_request` webhook (opened, edited, synchronize, reopened).\n\n"
     "**Settings**: API URLs, Gemini models (main + fallback), AI on/off, paths of the guidelines and of `.prguard.toml`, "
     "webhook secret (HMAC check).\n\n**Parse PR event** verifies the signature and ignores other events. "
     "**Respond: accepted** answers 202 at once (GitHub gives up after 10 s); the check goes on.", 4)
note("Note: data", (1080, -120), (860, 300),
     "## 2. Collect (GitHub REST API)\nCommits, changed files with their patch, and - from the **base** branch, so a "
     "contributor cannot change the rules in their own PR - the guidelines file and `.prguard.toml`.", 5)
note("Note: processing", (1940, -180), (1320, 240),
     "## 3. Processing + AI\n**Rule checks** = the deterministic rules of `pr_guard.py` (they block).\n"
     "**Gemini review** (free tier) = guidelines + diff -> structured JSON (advisory, `ai_blocking` to change it). "
     "Quota exhausted -> **fallback model**; if no model answers, the rule checks still produce a report.", 6)
note("Note: output", (3260, -120), (1300, 300),
     "## 4. Integrations + 5. Result\nCommit status `PR Guardian` (green/red check on the PR, can be made a required "
     "check with branch protection) + one PR comment, updated on every push instead of duplicated.\n"
     "The maintainer reads it and decides (human in the loop).", 3)

connections = {}


def link(src, *targets, branch=0):
    outs = connections.setdefault(src, {"main": []})["main"]
    while len(outs) <= branch:
        outs.append([])
    outs[branch] += [{"node": t, "type": "main", "index": 0} for t in targets]


link("GitHub PR webhook", "Settings")
link("Settings", "Parse PR event")
link("Parse PR event", "Relevant PR event?")
link("Relevant PR event?", "Respond: accepted", branch=0)
link("Respond: accepted", "Get PR commits")
link("Relevant PR event?", "Respond: ignored", branch=1)
link("Get PR commits", "Get PR files")
link("Get PR files", "Get guidelines")
link("Get guidelines", "Get .prguard.toml")
link("Get .prguard.toml", "Rule checks")
link("Rule checks", "AI review enabled?")
link("AI review enabled?", "Gemini review", branch=0)
link("AI review enabled?", "Build report", branch=1)
link("Gemini review", "Try fallback model?")
link("Try fallback model?", "Gemini review (fallback model)", branch=0)
link("Try fallback model?", "Build report", branch=1)
link("Gemini review (fallback model)", "Build report")
link("Build report", "Set commit status")
link("Set commit status", "Find previous report")
link("Find previous report", "Prepare comment")
link("Prepare comment", "Report already posted?")
link("Report already posted?", "Update PR comment", branch=0)
link("Report already posted?", "Create PR comment", branch=1)

workflow = {
    "name": "PR Guardian - contribution guidelines check",
    "nodes": nodes,
    "connections": connections,
    "settings": {"executionOrder": "v1"},
    "pinData": {},
    "active": False,
    "meta": {"templateCredsSetupCompleted": False},
    "tags": [],
}

if __name__ == "__main__":
    out = HERE / "pr-guardian.workflow.json"
    out.write_text(json.dumps(workflow, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"✓ {out.relative_to(ROOT)} ({len([n for n in nodes if 'stickyNote' not in n['type']])} nodes)")
