#!/usr/bin/env python3
"""
PR Guardian - automatic contribution-guidelines compliance check
that runs BEFORE a Pull Request is opened.

Two layers:
  1. Deterministic checks (fast, free, 100% reproducible): branch name,
     commit messages, PR title/description, diff size, tests, changelog,
     secrets, forbidden files, debug leftovers, merge commits.
  2. Generative-AI review (Gemini, free tier): reads CONTRIBUTING.md + the diff and
     flags guideline violations that regexes cannot see (naming, missing
     docs, unclear PR description, scope creep...). Returns structured JSON.

The human stays in control: AI findings are advisory by default, the
developer reads the report and decides. Only deterministic "error"
findings block the push / the PR (exit code 1).

Usage:
  python pr_guard.py --init                # generate .prguard.toml from CONTRIBUTING.md
  python pr_guard.py                       # check current branch vs main
  python pr_guard.py --base origin/main --title "feat: add login" --body-file pr.md
  python pr_guard.py --no-ai               # deterministic checks only
  python pr_guard.py --suggest-description # AI drafts a PR description for you
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
try:                      # Python 3.11+
    import tomllib
except ImportError:       # older Python: `pip install tomli`, or defaults are used
    try:
        import tomli as tomllib
    except ImportError:
        tomllib = None
from dataclasses import dataclass, field, asdict
from pathlib import Path

VERSION = "1.1.0"
HERE = Path(__file__).resolve().parent

# --------------------------------------------------------------------------- #
# Data model
# --------------------------------------------------------------------------- #

@dataclass
class Finding:
    rule: str            # e.g. "commit-message"
    severity: str        # "error" (blocks) | "warning" (advisory) | "info"
    message: str
    file: str | None = None
    suggestion: str | None = None
    source: str = "rule"  # "rule" (deterministic) | "ai"


@dataclass
class Context:
    repo: Path
    base: str
    branch: str
    commits: list[tuple[str, str]]          # (sha, subject)
    merge_commits: list[str]
    changed_files: list[tuple[str, str]]    # (status, path)
    numstat: dict[str, tuple[int, int]]     # path -> (added, deleted)
    added_lines: dict[str, list[tuple[int, str]]]  # path -> [(lineno, text)]
    diff: str
    title: str
    body: str
    config: dict = field(default_factory=dict)


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #

DEFAULT_CONFIG: dict = {
    "base_branch": "main",
    "guidelines_file": "CONTRIBUTING.md",
    "branch": {"pattern": r"^(feat|fix|docs|chore|refactor|test|perf)/[a-z0-9][a-z0-9-]*$"},
    "commits": {
        "pattern": r"^(feat|fix|docs|chore|refactor|test|perf|style|build|ci)(\([a-z0-9-]+\))?!?: [a-z].+",
        "max_subject_length": 72,
        "forbidden_words": ["wip", "fixup!", "squash!", "tmp", "asdf"],
        "allow_merge_commits": False,
    },
    "pull_request": {
        "required_sections": ["## Summary", "## How to test", "## Related issue"],
        "min_body_length": 80,
    },
    "size": {"max_changed_lines": 400, "max_changed_files": 20, "max_file_kb": 500},
    "tests": {
        "required": True,
        "source_globs": ["src/*", "src/**/*", "lib/**/*", "app/**/*"],
        "test_globs": ["tests/*", "tests/**/*", "test/**/*", "*_test.*", "test_*.*", "*.test.*", "*.spec.*"],
    },
    "changelog": {"file": "CHANGELOG.md", "required_for": ["feat", "fix", "perf"]},  # [] = never, ["*"] = always
    "forbidden_files": [".env", "*.pem", "*.key", "id_rsa*", "*.sqlite", "*.log", ".DS_Store", "node_modules/*"],
    "debug_patterns": [r"\bconsole\.log\(", r"\bdebugger;", r"\bpdb\.set_trace\(", r"\bbreakpoint\(\)", r"^\s*print\("],
    "todo_pattern": r"\b(TODO|FIXME)\b(?!.*#\d+)",
    "ai": {
        "enabled": True,
        "model": "gemini-3.8-flash",                                  # free tier
        "fallback_models": ["gemini-3.6-flash", "gemini-3.5-flash-lite"],  # used when a free quota is exhausted
        "max_output_tokens": 16384,
        "max_retry_wait": 20,        # seconds: wait at most this long when Google asks to retry later
        "max_diff_chars": 60_000,     # keeps requests small for the free tier
        "blocking": False,
    },
}


def deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(repo: Path, explicit: str | None) -> dict:
    path = Path(explicit) if explicit else repo / ".prguard.toml"
    if path.exists() and tomllib is None:
        print("PR Guardian: Python < 3.11 without 'tomli' - ignoring .prguard.toml, using defaults.", file=sys.stderr)
    elif path.exists():
        with open(path, "rb") as f:
            return deep_merge(DEFAULT_CONFIG, tomllib.load(f))
    return DEFAULT_CONFIG


# --------------------------------------------------------------------------- #
# Git helpers
# --------------------------------------------------------------------------- #

def git(repo: Path, *args: str, check: bool = True) -> str:
    res = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    if check and res.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {res.stderr.strip()}")
    return res.stdout


def resolve_base(repo: Path, base: str) -> str:
    for candidate in (base, f"origin/{base}"):
        if git(repo, "rev-parse", "--verify", "--quiet", candidate, check=False).strip():
            return candidate
    raise RuntimeError(f"Base branch '{base}' not found (tried '{base}' and 'origin/{base}').")


def parse_added_lines(diff: str) -> dict[str, list[tuple[int, str]]]:
    """Return the added lines of a unified diff, per file, with new-file line numbers."""
    result: dict[str, list[tuple[int, str]]] = {}
    current, lineno = None, 0
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = line[4:]
            current = path[2:] if path.startswith("b/") else None
            if current:
                result.setdefault(current, [])
        elif line.startswith("@@"):
            m = re.search(r"\+(\d+)", line)
            lineno = int(m.group(1)) if m else 0
        elif current is None:
            continue
        elif line.startswith("+") and not line.startswith("+++"):
            result[current].append((lineno, line[1:]))
            lineno += 1
        elif not line.startswith("-"):
            lineno += 1
    return result


def collect_context(repo: Path, base: str, title: str | None, body: str | None, config: dict) -> Context:
    base_ref = resolve_base(repo, base)
    merge_base = git(repo, "merge-base", base_ref, "HEAD").strip()
    branch = os.environ.get("GITHUB_HEAD_REF") or git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()

    log = git(repo, "log", "--no-merges", "--format=%h%x00%s", f"{merge_base}..HEAD")
    commits = [tuple(l.split("\x00", 1)) for l in log.splitlines() if l]
    merges = git(repo, "log", "--merges", "--format=%h", f"{merge_base}..HEAD").split()

    name_status = git(repo, "diff", "--name-status", "--find-renames", merge_base, "HEAD")
    changed = []
    for l in name_status.splitlines():
        parts = l.split("\t")
        changed.append((parts[0][0], parts[-1]))

    numstat = {}
    for l in git(repo, "diff", "--numstat", "--find-renames", merge_base, "HEAD").splitlines():
        a, d, p = l.split("\t", 2)
        numstat[p.split(" => ")[-1].rstrip("}")] = (int(a) if a != "-" else 0, int(d) if d != "-" else 0)

    diff = git(repo, "diff", "--unified=3", merge_base, "HEAD")

    # PR title / body: CLI > environment (CI) > fallback on last commit
    if title is None:
        title = os.environ.get("PR_TITLE") or (commits[0][1] if commits else "")
    if body is None:
        body = os.environ.get("PR_BODY", "")

    return Context(repo, base_ref, branch, commits, merges, changed, numstat,
                   parse_added_lines(diff), diff, title, body, config)


# --------------------------------------------------------------------------- #
# Deterministic checks - each returns a list of Findings
# --------------------------------------------------------------------------- #

def match_any(path: str, globs: list[str]) -> bool:
    name = path.rsplit("/", 1)[-1]
    return any(fnmatch.fnmatch(path, g) or fnmatch.fnmatch(name, g) for g in globs)


def check_branch(ctx: Context) -> list[Finding]:
    pattern = ctx.config["branch"]["pattern"]
    if ctx.branch in ("main", "master", "develop"):
        return [Finding("branch-name", "error", f"You are on '{ctx.branch}'. Work on a feature branch.",
                        suggestion="git switch -c feat/short-description")]
    if not re.match(pattern, ctx.branch):
        return [Finding("branch-name", "error", f"Branch '{ctx.branch}' does not follow the naming convention.",
                        suggestion="Use <type>/<short-kebab-description>, e.g. feat/add-login-form")]
    return []


def check_commits(ctx: Context) -> list[Finding]:
    cfg = ctx.config["commits"]
    out: list[Finding] = []
    if not ctx.commits:
        out.append(Finding("commits", "error", f"No commits between {ctx.base} and HEAD - nothing to open a PR for."))
    for sha, subject in ctx.commits:
        if not re.match(cfg["pattern"], subject):
            out.append(Finding("commit-message", "error", f"{sha} '{subject}' is not a Conventional Commit.",
                               suggestion="Format: type(scope): lowercase description - e.g. 'fix(auth): handle expired token'"))
        if len(subject) > cfg["max_subject_length"]:
            out.append(Finding("commit-message", "warning",
                               f"{sha} subject is {len(subject)} chars (max {cfg['max_subject_length']})."))
        lowered = subject.lower()
        for w in cfg["forbidden_words"]:
            if re.search(rf"(^|\W){re.escape(w)}(\W|$)", lowered):
                out.append(Finding("commit-message", "error", f"{sha} contains '{w}': squash or reword it before opening the PR.",
                                   suggestion="git rebase -i " + ctx.base))
                break
    if ctx.merge_commits and not cfg["allow_merge_commits"]:
        out.append(Finding("history", "error", f"{len(ctx.merge_commits)} merge commit(s) found in the branch.",
                           suggestion=f"Rebase instead of merging: git fetch && git rebase {ctx.base}"))
    return out


def check_pr_metadata(ctx: Context) -> list[Finding]:
    cfg = ctx.config["pull_request"]
    out: list[Finding] = []
    if not re.match(ctx.config["commits"]["pattern"], ctx.title or ""):
        out.append(Finding("pr-title", "error", f"PR title '{ctx.title}' must follow Conventional Commits.",
                           suggestion="e.g. 'feat(cart): allow coupon codes'"))
    if not ctx.body.strip():
        out.append(Finding("pr-description", "warning", "No PR description provided (use --body-file or PR_BODY).",
                           suggestion="Run with --suggest-description to get an AI draft based on the diff."))
        return out
    missing = [s for s in cfg["required_sections"] if s.lower() not in ctx.body.lower()]
    if missing:
        out.append(Finding("pr-description", "error", "PR description is missing section(s): " + ", ".join(missing),
                           suggestion="Use .github/pull_request_template.md"))
    if len(ctx.body.strip()) < cfg["min_body_length"]:
        out.append(Finding("pr-description", "warning", f"PR description is very short ({len(ctx.body.strip())} chars)."))
    return out


def check_size(ctx: Context) -> list[Finding]:
    cfg = ctx.config["size"]
    out: list[Finding] = []
    total = sum(a + d for a, d in ctx.numstat.values())
    if total > cfg["max_changed_lines"]:
        out.append(Finding("pr-size", "warning", f"{total} lines changed (guideline: <= {cfg['max_changed_lines']}).",
                           suggestion="Split the work into smaller, focused PRs."))
    if len(ctx.changed_files) > cfg["max_changed_files"]:
        out.append(Finding("pr-size", "warning", f"{len(ctx.changed_files)} files changed (guideline: <= {cfg['max_changed_files']})."))
    for status, path in ctx.changed_files:
        p = ctx.repo / path
        if status != "D" and p.is_file() and p.stat().st_size > cfg["max_file_kb"] * 1024:
            out.append(Finding("large-file", "error", f"File is {p.stat().st_size // 1024} KB (max {cfg['max_file_kb']} KB).",
                               file=path, suggestion="Use Git LFS or keep binaries out of the repository."))
    return out


def check_tests_and_changelog(ctx: Context) -> list[Finding]:
    out: list[Finding] = []
    tcfg, ccfg = ctx.config["tests"], ctx.config["changelog"]
    paths = [p for s, p in ctx.changed_files if s != "D"]
    test_files = [p for p in paths if match_any(p, tcfg["test_globs"])]
    src_files = [p for p in paths if match_any(p, tcfg["source_globs"]) and p not in test_files]
    if tcfg.get("required", True) and src_files and not test_files:
        out.append(Finding("tests", "error", f"{len(src_files)} source file(s) changed but no test file was added or updated.",
                           file=src_files[0], suggestion="Add or update a test that covers the change."))

    types = {m.group(1) for _, s in ctx.commits if (m := re.match(r"^(\w+)", s))}
    required_for = set(ccfg["required_for"])
    matched = types & required_for
    needed = bool(matched) or ("*" in required_for and bool(ctx.commits))
    if needed and ccfg["file"] not in [p for _, p in ctx.changed_files]:
        kind = f"a {'/'.join(sorted(matched))} change" if matched else "this change"
        out.append(Finding("changelog", "error", f"{ccfg['file']} was not updated for {kind}.",
                           suggestion=f"Add an entry for your change in {ccfg['file']}."))
    return out


SECRET_PATTERNS = {
    "AWS access key": r"AKIA[0-9A-Z]{16}",
    "Private key": r"-----BEGIN (RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----",
    "Anthropic API key": r"sk-ant-[A-Za-z0-9_\-]{20,}",
    "Google API key": r"\bAIza[0-9A-Za-z_\-]{35}\b",
    "OpenAI-style key": r"\bsk-[A-Za-z0-9]{32,}\b",
    "GitHub token": r"\bgh[pousr]_[A-Za-z0-9]{36,}\b",
    "Slack token": r"\bxox[abpr]-[A-Za-z0-9-]{10,}",
    "Hard-coded password/secret": r"(?i)\b(password|passwd|secret|api_?key|token)\b\s*[:=]\s*['\"][^'\"\s]{8,}['\"]",
}


def check_content(ctx: Context) -> list[Finding]:
    out: list[Finding] = []
    for status, path in ctx.changed_files:
        if status != "D" and match_any(path, ctx.config["forbidden_files"]):
            out.append(Finding("forbidden-file", "error", "This file must never be committed.", file=path,
                               suggestion=f"git rm --cached {path} and add it to .gitignore"))

    debug_re = [re.compile(p) for p in ctx.config["debug_patterns"]]
    todo_re = re.compile(ctx.config["todo_pattern"])
    for path, lines in ctx.added_lines.items():
        is_test = match_any(path, ctx.config["tests"]["test_globs"])
        is_doc = path.endswith((".md", ".txt", ".rst"))
        for lineno, text in lines:
            label = next((l for l, pat in SECRET_PATTERNS.items() if re.search(pat, text)), None)
            if label:  # one finding per line, most specific pattern first
                out.append(Finding("secret", "error", f"Possible {label} committed.", file=f"{path}:{lineno}",
                                   suggestion="Remove it, rotate the credential, and load it from an environment variable."))
            if not is_test and not is_doc and any(r.search(text) for r in debug_re):
                out.append(Finding("debug-code", "warning", f"Debug statement left in code: `{text.strip()[:60]}`",
                                   file=f"{path}:{lineno}", suggestion="Remove it or use the project logger."))
            if not is_doc and todo_re.search(text):
                out.append(Finding("todo", "warning", "TODO/FIXME without an issue reference.", file=f"{path}:{lineno}",
                                   suggestion="Reference an issue, e.g. 'TODO(#123): ...'"))
    return out


DETERMINISTIC_CHECKS = [check_branch, check_commits, check_pr_metadata, check_size,
                        check_tests_and_changelog, check_content]


# --------------------------------------------------------------------------- #
# Generative-AI layer (Gemini API, free tier)
# --------------------------------------------------------------------------- #

AI_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "guideline": {"type": "string"},
                    "severity": {"type": "string", "enum": ["error", "warning", "info"]},
                    "file": {"type": "string"},
                    "message": {"type": "string"},
                    "suggestion": {"type": "string"},
                },
                "required": ["guideline", "severity", "file", "message", "suggestion"],
                "additionalProperties": False,
            },
        },
        "suggested_description": {"type": "string"},
    },
    "required": ["summary", "findings", "suggested_description"],
    "additionalProperties": False,
}


def build_ai_prompt(ctx: Context, guidelines: str, rule_findings: list[Finding]) -> str:
    template = (HERE / "prompts" / "review_prompt.md").read_text(encoding="utf-8")
    diff = ctx.diff
    max_chars = ctx.config["ai"]["max_diff_chars"]
    truncated = len(diff) > max_chars
    if truncated:
        # Never send a silently truncated diff: say so explicitly to the model.
        diff = diff[:max_chars] + "\n\n[... DIFF TRUNCATED - only the first part is shown ...]"
    already = "\n".join(f"- [{f.rule}] {f.message}" for f in rule_findings) or "- none"
    return (template
            .replace("{{GUIDELINES}}", guidelines)
            .replace("{{BRANCH}}", ctx.branch)
            .replace("{{TITLE}}", ctx.title or "(none)")
            .replace("{{BODY}}", ctx.body or "(empty)")
            .replace("{{COMMITS}}", "\n".join(f"- {s}" for _, s in ctx.commits) or "- none")
            .replace("{{ALREADY_FOUND}}", already)
            .replace("{{DIFF}}", diff))


GUIDELINE_CANDIDATES = ["CONTRIBUTING.md", ".github/CONTRIBUTING.md", "docs/CONTRIBUTING.md",
                        "CONTRIBUTING.rst", "CONTRIBUTING.txt", "CONTRIBUTING"]


def find_guidelines(repo: Path, configured: str | None = None) -> Path | None:
    """Return the contribution guidelines file of the repository, or None."""
    for name in ([configured] if configured else []) + GUIDELINE_CANDIDATES:
        path = repo / name
        if path.is_file():
            return path
    return None


GEMINI_API = "https://generativelanguage.googleapis.com/v1beta"
RETRYABLE = {429, 500, 502, 503, 504}


def gemini_key() -> str:
    return os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or ""


def gemini_request(system: str, prompt: str, schema: dict, max_tokens: int) -> dict:
    """Body of a generateContent request with a JSON-schema constrained answer."""
    return {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "responseJsonSchema": schema,
                             "maxOutputTokens": max_tokens},
    }


def parse_gemini_response(data: dict) -> tuple[dict | None, str]:
    """Extract the JSON answer of a generateContent response. Returns (data, "") or (None, reason)."""
    block = (data.get("promptFeedback") or {}).get("blockReason")
    if block:
        return None, f"prompt blocked by the model ({block})"
    candidates = data.get("candidates") or []
    if not candidates:
        return None, "empty response"
    cand = candidates[0]
    reason = cand.get("finishReason", "STOP")
    text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts", []) if not p.get("thought"))
    if reason == "MAX_TOKENS":
        return None, "output truncated (MAX_TOKENS)"
    if reason not in ("STOP", "FINISH_REASON_UNSPECIFIED"):
        return None, f"the model stopped ({reason})"
    try:
        return json.loads(text), ""
    except json.JSONDecodeError:
        return None, "invalid JSON returned"


def _retry_delay(error_body: dict) -> float | None:
    """Delay suggested by Google in a 429 answer (google.rpc.RetryInfo), in seconds."""
    for detail in (error_body.get("error") or {}).get("details") or []:
        if str(detail.get("@type", "")).endswith("RetryInfo"):
            m = re.match(r"([\d.]+)s", str(detail.get("retryDelay", "")))
            if m:
                return float(m.group(1))
    return None


def call_gemini(ai_cfg: dict, system: str, prompt: str, schema: dict,
                opener=urllib.request.urlopen, sleep=time.sleep) -> tuple[dict | None, str, str, str]:
    """Send one structured-output request to Gemini (REST, standard library only).

    Free-tier friendly: on quota exhaustion (429) it waits the delay Google asks for (if short),
    then moves on to the next model of `fallback_models` - each model has its own free quota.
    Returns (data, "", "", model) or (None, reason, severity, ""). Never raises: the rule checks
    must keep working without the AI.
    """
    key = gemini_key()
    if not key:
        return None, "GEMINI_API_KEY is not set (free key: https://aistudio.google.com/apikey)", "info", ""
    base = (os.environ.get("GEMINI_BASE_URL") or ai_cfg.get("api_url") or GEMINI_API).rstrip("/")
    body = json.dumps(gemini_request(system, prompt, schema, int(ai_cfg.get("max_output_tokens", 16384)))).encode()
    models = [ai_cfg["model"], *[m for m in ai_cfg.get("fallback_models", []) if m != ai_cfg["model"]]]
    problems: list[str] = []
    for model in models:
        for attempt in range(2):
            req = urllib.request.Request(f"{base}/models/{model}:generateContent", data=body, method="POST",
                                         headers={"Content-Type": "application/json", "x-goog-api-key": key})
            try:
                with opener(req, timeout=float(ai_cfg.get("timeout", 120))) as res:
                    data = json.loads(res.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                try:
                    err = json.loads(e.read().decode("utf-8") or "{}")
                except (ValueError, OSError):
                    err = {}
                finally:
                    e.close()
                message = str((err.get("error") or {}).get("message", ""))
                if e.code in (401, 403) or (e.code == 400 and "api key" in message.lower()):
                    return None, "GEMINI_API_KEY is invalid or not allowed", "info", ""
                if e.code in RETRYABLE and attempt == 0:
                    delay = _retry_delay(err) if e.code == 429 else 2.0
                    if delay is not None and delay <= float(ai_cfg.get("max_retry_wait", 20)):
                        sleep(delay)
                        continue
                if e.code in RETRYABLE or e.code == 404:      # quota / overload / model not available
                    problems.append(f"{model}: HTTP {e.code}")
                    break
                return None, f"API error (HTTP {e.code}: {message[:120]})", "warning", ""
            except (urllib.error.URLError, TimeoutError, OSError):
                return None, "network unavailable", "warning", ""
            result, reason = parse_gemini_response(data)
            if result is not None:
                return result, "", "", model
            problems.append(f"{model}: {reason}")
            break
    quota = any("HTTP 429" in p for p in problems)
    hint = " - free quota used up (daily quotas reset at midnight Pacific time)" if quota else ""
    return None, f"no model answered ({'; '.join(problems)}){hint}", "warning", ""


REVIEW_SYSTEM = ("You are a meticulous open-source maintainer. You review a change against the "
                 "project's CONTRIBUTING guidelines BEFORE the pull request is opened. "
                 "Only report real, specific violations of the guidelines, citing the guideline.")


def run_ai_review(ctx: Context, rule_findings: list[Finding]) -> tuple[list[Finding], str, str]:
    """Returns (findings, summary, suggested_description). Never raises: degrades gracefully."""
    guidelines_path = find_guidelines(ctx.repo, ctx.config["guidelines_file"])
    if guidelines_path is None:
        return [Finding("ai-review", "warning", f"AI review skipped: {ctx.config['guidelines_file']} not found.", source="ai")], "", ""

    prompt = build_ai_prompt(ctx, guidelines_path.read_text(encoding="utf-8"), rule_findings)
    data, reason, level, model = call_gemini(ctx.config["ai"], REVIEW_SYSTEM, prompt, AI_SCHEMA)
    if data is None:
        return [Finding("ai-review", level, f"AI review skipped: {reason}.", source="ai")], "", ""
    if model != ctx.config["ai"]["model"]:
        rule_note = Finding("ai-review", "info", f"AI review done by fallback model {model} (quota of "
                            f"{ctx.config['ai']['model']} exhausted or unavailable).", source="ai")
    else:
        rule_note = None

    blocking = ctx.config["ai"]["blocking"]
    findings = []
    for f in data.get("findings", []):
        sev = f["severity"]
        if sev == "error" and not blocking:
            sev = "warning"  # human-in-the-loop: AI never blocks unless the team opts in
        findings.append(Finding(f"ai:{f['guideline']}"[:60], sev, f["message"],
                                file=f["file"] or None, suggestion=f["suggestion"] or None, source="ai"))
    if rule_note:
        findings.append(rule_note)
    return findings, data.get("summary", ""), data.get("suggested_description", "")


# --------------------------------------------------------------------------- #
# Init: turn ANY project's guidelines into a .prguard.toml
# --------------------------------------------------------------------------- #
# Both methods (AI and heuristic) produce the same intermediate "settings" dict,
# which settings_to_config() turns into the configuration format above.

SECTIONS = ["general", "branch", "commits", "pull_request", "size", "tests", "changelog", "files"]
_str_list = {"type": "array", "items": {"type": "string"}}
INIT_SCHEMA = {
    "type": "object",
    "properties": {
        "base_branch": {"type": "string"},
        "branch_types": _str_list,
        "conventional_commits": {"type": "boolean"},
        "commit_types": _str_list,
        "subject_lowercase": {"type": "boolean"},
        "max_subject_length": {"type": "integer"},
        "allow_merge_commits": {"type": "boolean"},
        "forbidden_commit_words": _str_list,
        "required_pr_sections": _str_list,
        "min_body_length": {"type": "integer"},
        "max_changed_lines": {"type": "integer"},
        "max_changed_files": {"type": "integer"},
        "max_file_kb": {"type": "integer"},
        "tests_required": {"type": "boolean"},
        "changelog_required": {"type": "boolean"},
        "changelog_file": {"type": "string"},
        "changelog_required_for": _str_list,
        "extra_forbidden_files": _str_list,
        "evidence": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"section": {"type": "string", "enum": SECTIONS}, "quote": {"type": "string"}},
                "required": ["section", "quote"],
                "additionalProperties": False,
            },
        },
        "ai_only_rules": _str_list,
    },
    "required": ["base_branch", "branch_types", "conventional_commits", "commit_types", "subject_lowercase",
                 "max_subject_length", "allow_merge_commits", "forbidden_commit_words", "required_pr_sections",
                 "min_body_length", "max_changed_lines", "max_changed_files", "max_file_kb", "tests_required",
                 "changelog_required", "changelog_file", "changelog_required_for", "extra_forbidden_files",
                 "evidence", "ai_only_rules"],
    "additionalProperties": False,
}

DEFAULT_COMMIT_TYPES = ["feat", "fix", "docs", "chore", "refactor", "test", "perf", "style", "build", "ci"]
BRANCH_TYPE_WORDS = ["feat", "feature", "fix", "bugfix", "hotfix", "docs", "doc", "chore", "refactor",
                     "test", "tests", "perf", "release", "ci", "build", "style"]
INIT_SYSTEM = ("You convert a software project's contribution guidelines into machine-checkable settings. "
               "You only encode rules that are actually written in the guidelines.")


def _line_of(text: str, m: re.Match) -> str:
    start = text.rfind("\n", 0, m.start()) + 1
    end = text.find("\n", m.end())
    return text[start:end if end != -1 else None].strip()[:160]


def heuristic_settings(text: str) -> dict:
    """Offline fallback: extract settings from the guidelines with regular expressions.

    Principle: a rule is only enforced if the text mentions it; otherwise it is relaxed.
    """
    low = text.lower()
    ev: list[dict] = []
    paragraphs = re.split(r"\n\s*\n", text)

    def find(section: str, pattern: str, source: str = text, flags: int = re.I) -> re.Match | None:
        m = re.search(pattern, source, flags)
        if m:
            ev.append({"section": section, "quote": _line_of(source, m)})
        return m

    # Base branch
    m = find("general", r"(?:against|onto|into|from|off|target(?:ing)?|on top of|rebase on)\s+(?:the\s+)?`?(main|master|develop|dev)\b`?")
    base = m.group(1).lower() if m else ("master" if "`master`" in low and "`main`" not in low else "main")

    # Branch types: only in paragraphs that talk about branches
    branch_types: list[str] = []
    for para in paragraphs:
        if "branch" not in para.lower():
            continue
        for word in re.findall(r"(?:^|[\s`'\"(])(" + "|".join(BRANCH_TYPE_WORDS) + r")/", para, re.M):
            if word not in branch_types:
                branch_types.append(word)
        listed = re.search(r"(?:allowed |branch )?(?:types|prefixes)\s*(?:are)?\s*:\s*([a-z ,`/]+)", para, re.I)
        if listed:
            for word in re.findall(r"[a-z]+", listed.group(1).lower()):
                if word in BRANCH_TYPE_WORDS and word not in branch_types:
                    branch_types.append(word)
    if branch_types:
        ev.append({"section": "branch", "quote": "branch prefixes found: " + ", ".join(branch_types)})

    conventional = bool(find("commits", r"conventional\s+commits?"))
    commit_para = next((p for p in paragraphs if re.search(r"commit", p, re.I)), "")
    m = find("commits", r"\b(\d{2,3})\s*(?:characters|chars)\b")
    max_len = int(m.group(1)) if m and 30 <= int(m.group(1)) <= 200 else 72
    lowercase = "lowercase" in commit_para.lower() or bool(re.search(r"\):\s*lowercase", low))
    no_merge = bool(find("commits", r"(no|avoid|do not create|don't create|without)\s+merge commits?|rebase (on|onto)"))
    forbidden_words = ["wip", "fixup!", "squash!", "tmp"] if find("commits", r"\bwip\b|fixup!") else []

    sections = []   # headings quoted in a paragraph about the PR description / template
    for para in paragraphs:
        if not re.search(r"pull request|\bPR\b|description|template", para, re.I):
            continue
        for h in re.findall(r"`(#{1,3} [^`\n]+)`", para):
            if h.strip() not in sections and "unreleased" not in h.lower():
                sections.append(h.strip())
    if sections:
        ev.append({"section": "pull_request", "quote": "required headings: " + ", ".join(sections)})

    m = find("size", r"\b(\d{2,5})\s+(?:changed\s+)?lines\b")
    max_lines = int(m.group(1)) if m else 400
    m = find("size", r"\b(\d{1,3})\s+(?:changed\s+)?files\b")
    max_files = int(m.group(1)) if m else 20
    m = find("size", r"\b(\d{1,5})\s*(KB|MB)\b")
    max_kb = (int(m.group(1)) * (1024 if m.group(2).upper() == "MB" else 1)) if m else 500

    tests_required = bool(find("tests", r"\b(must|should|required?|every|always|include|add|update)\b[^.\n]{0,60}\btests?\b"
                                        r"|\btests?\b[^.\n]{0,40}\b(required|must|mandatory)\b"))

    m = find("changelog", r"\b(CHANGELOG(?:\.\w+)?|CHANGES\.md|HISTORY\.md|NEWS\.md)\b", flags=0)
    changelog_file = m.group(1) if m else "CHANGELOG.md"
    if changelog_file.upper() == "CHANGELOG":
        changelog_file = "CHANGELOG.md"
    required_for: list[str] = []
    if m:
        near = text[max(0, m.start() - 300): m.end() + 300]
        required_for = [t for t in ("feat", "fix", "perf") if re.search(rf"`?\b{t}\b`?", near)] if conventional else []
        required_for = required_for or (["feat", "fix", "perf"] if conventional else ["*"])

    return {
        "base_branch": base, "branch_types": branch_types, "conventional_commits": conventional,
        "commit_types": DEFAULT_COMMIT_TYPES, "subject_lowercase": lowercase, "max_subject_length": max_len,
        "allow_merge_commits": not no_merge, "forbidden_commit_words": forbidden_words,
        "required_pr_sections": sections, "min_body_length": 80 if sections else 0,
        "max_changed_lines": max_lines, "max_changed_files": max_files, "max_file_kb": max_kb,
        "tests_required": tests_required, "changelog_required": bool(m), "changelog_file": changelog_file,
        "changelog_required_for": required_for, "extra_forbidden_files": [],
        "evidence": ev, "ai_only_rules": [],
    }


def settings_to_config(s: dict, guidelines_name: str) -> dict:
    """Map the intermediate settings (AI or heuristic) to the .prguard.toml structure."""
    def word(x: str) -> str:
        return re.escape(x.strip().lower())

    types = [word(t) for t in s["branch_types"] if t.strip()]
    branch_pattern = (rf"^({'|'.join(types)})/[A-Za-z0-9][A-Za-z0-9._-]*$" if types else r"^\S+$")
    ctypes = [word(t) for t in (s["commit_types"] or DEFAULT_COMMIT_TYPES) if t.strip()]
    if s["conventional_commits"]:
        first = "[a-z]" if s["subject_lowercase"] else r"\S"
        commit_pattern = rf"^({'|'.join(ctypes)})(\([A-Za-z0-9._/-]+\))?!?: {first}.*"
    else:
        commit_pattern = r"^\S.*"
    changelog_for = s["changelog_required_for"] if s["changelog_required"] else []
    forbidden = list(DEFAULT_CONFIG["forbidden_files"])
    forbidden += [f for f in s["extra_forbidden_files"] if f not in forbidden]
    return {
        "base_branch": s["base_branch"] or "main",
        "guidelines_file": guidelines_name,
        "forbidden_files": forbidden,
        "branch": {"pattern": branch_pattern},
        "commits": {"pattern": commit_pattern, "max_subject_length": max(20, s["max_subject_length"]),
                    "forbidden_words": s["forbidden_commit_words"], "allow_merge_commits": s["allow_merge_commits"]},
        "pull_request": {"required_sections": s["required_pr_sections"], "min_body_length": max(0, s["min_body_length"])},
        "size": {"max_changed_lines": max(1, s["max_changed_lines"]), "max_changed_files": max(1, s["max_changed_files"]),
                 "max_file_kb": max(1, s["max_file_kb"])},
        "tests": {"required": s["tests_required"]},
        "changelog": {"file": s["changelog_file"] or "CHANGELOG.md", "required_for": changelog_for},
        "ai": {"enabled": True, "model": DEFAULT_CONFIG["ai"]["model"],
               "fallback_models": DEFAULT_CONFIG["ai"]["fallback_models"], "blocking": False},
    }


def toml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, str):
        if "\\" in v and "'" not in v and "\n" not in v:
            return f"'{v}'"          # literal string: regexes stay readable
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, list):
        return "[" + ", ".join(toml_value(x) for x in v) + "]"
    raise TypeError(f"unsupported TOML value: {v!r}")


def render_toml(config: dict, settings: dict, method: str) -> str:
    """Serialize the generated config, with the guideline quotes as comments (for human review)."""
    quotes: dict[str, list[str]] = {}
    for e in settings.get("evidence", []):
        q = e["quote"].replace("\n", " ")[:160]
        if q not in quotes.setdefault(e["section"], []):
            quotes[e["section"]].append(q)
    section_of = {"base_branch": "general", "guidelines_file": "general", "forbidden_files": "files"}
    out = [f"# PR Guardian configuration - generated by `pr_guard.py --init` ({method}) from {config['guidelines_file']}",
           f"# on {time.strftime('%Y-%m-%d')}. REVIEW IT before committing: it is a proposal, the maintainer decides.",
           "# Lines starting with '# >' quote the guideline each setting comes from.", ""]
    for q in quotes.get("general", []):
        out.append(f"# > {q}")
    for key, value in config.items():
        if not isinstance(value, dict):
            if section_of.get(key) == "files":
                out += [f"# > {q}" for q in quotes.get("files", [])]
            out.append(f"{key} = {toml_value(value)}")
    for key, value in config.items():
        if isinstance(value, dict):
            out += ["", f"[{key}]"]
            out += [f"# > {q}" for q in quotes.get(key, [])]
            out += [f"{k} = {toml_value(v)}" for k, v in value.items()]
    if settings.get("ai_only_rules"):
        out += ["", "# Rules that only the AI review can check (not encodable as settings):"]
        out += [f"#   - {r}" for r in settings["ai_only_rules"]]
    return "\n".join(out) + "\n"


def validate_config_text(text: str) -> dict:
    """Parse the generated TOML and compile every regex, so a broken file is never written."""
    if tomllib is None:
        raise RuntimeError("Python 3.11+ (or `pip install tomli`) is needed to validate the generated file")
    cfg = deep_merge(DEFAULT_CONFIG, tomllib.loads(text))
    for pattern in [cfg["branch"]["pattern"], cfg["commits"]["pattern"], cfg["todo_pattern"], *cfg["debug_patterns"]]:
        re.compile(pattern)
    return cfg


def run_init(repo: Path, guidelines: str | None, use_ai: bool, force: bool, output: str | None) -> int:
    path = find_guidelines(repo, guidelines)
    if path is None:
        print(f"PR Guardian: no contribution guidelines found in {repo} (looked for {', '.join(GUIDELINE_CANDIDATES)}).",
              file=sys.stderr)
        return 2
    target = Path(output) if output else repo / ".prguard.toml"
    if target.exists() and not force:
        print(f"PR Guardian: {target} already exists - use --force to overwrite it.", file=sys.stderr)
        return 2
    text = path.read_text(encoding="utf-8")
    rel = path.relative_to(repo).as_posix()
    print(f"PR Guardian: reading {rel} ({len(text.splitlines())} lines)...")

    settings, method = None, "heuristic"
    if use_ai:
        template = (HERE / "prompts" / "init_prompt.md").read_text(encoding="utf-8")
        prompt = template.replace("{{GUIDELINES}}", text)
        settings, reason, _, model = call_gemini(DEFAULT_CONFIG["ai"], INIT_SYSTEM, prompt, INIT_SCHEMA)
        if settings is None:
            print(f"  AI extraction unavailable ({reason}) - falling back to the heuristic extractor.")
        else:
            method = f"AI, {model}"
    if settings is None:
        settings = heuristic_settings(text)

    config = settings_to_config(settings, rel)
    rendered = render_toml(config, settings, method)
    try:
        validate_config_text(rendered)
    except Exception as e:   # tomllib error, bad regex from the model...
        print(f"PR Guardian: the generated configuration is invalid ({e}); nothing was written.", file=sys.stderr)
        return 2
    target.write_text(rendered, encoding="utf-8")
    print(f"✓ {target} written (method: {method}). Review it, then commit it with your repository.")
    print(f"  branch pattern : {config['branch']['pattern']}")
    print(f"  commit pattern : {config['commits']['pattern']}")
    print(f"  PR sections    : {', '.join(config['pull_request']['required_sections']) or '(none)'}")
    print(f"  tests required : {config['tests']['required']}   changelog for: {config['changelog']['required_for'] or 'never'}")
    return 0


# --------------------------------------------------------------------------- #
# Reporting
# --------------------------------------------------------------------------- #

ICON = {"error": "✗", "warning": "!", "info": "i"}


def render_console(findings: list[Finding], ctx: Context, ai_summary: str, elapsed: float, ai_ran: bool = True) -> str:
    use_color = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
    red, yellow, dim, bold, reset = ("\033[31m", "\033[33m", "\033[2m", "\033[1m", "\033[0m") if use_color else ("",) * 5
    color = {"error": red, "warning": yellow, "info": dim}
    lines = [f"{bold}PR Guardian v{VERSION}{reset}  {dim}{ctx.branch} -> {ctx.base} | "
             f"{len(ctx.commits)} commit(s), {len(ctx.changed_files)} file(s){reset}", ""]
    for source, label in (("rule", "Rule checks"), ("ai", "AI guideline review")):
        group = [f for f in findings if f.source == source]
        lines.append(f"{bold}{label}{reset}")
        if source == "ai" and not ai_ran:
            lines.append(f"  {dim}- skipped (--no-ai or disabled in config){reset}")
        elif not group:
            lines.append(f"  ✓ all good")
        for f in group:
            loc = f"  {dim}{f.file}{reset}" if f.file else ""
            lines.append(f"  {color[f.severity]}{ICON[f.severity]} [{f.rule}]{reset} {f.message}{loc}")
            if f.suggestion:
                lines.append(f"      {dim}-> {f.suggestion}{reset}")
        lines.append("")
    if ai_summary:
        lines += [f"{bold}AI summary{reset}", f"  {ai_summary}", ""]
    errors = sum(f.severity == "error" for f in findings)
    warnings = sum(f.severity == "warning" for f in findings)
    verdict = f"{red}{bold}BLOCKED{reset}" if errors else f"{bold}READY FOR PR{reset}"
    lines.append(f"{verdict}  {errors} error(s), {warnings} warning(s)  {dim}({elapsed:.1f}s){reset}")
    return "\n".join(lines)


def render_markdown(findings: list[Finding], ctx: Context, ai_summary: str) -> str:
    errors = sum(f.severity == "error" for f in findings)
    warnings = sum(f.severity == "warning" for f in findings)
    out = [f"## PR Guardian report",
           f"**Verdict:** {'Blocked' if errors else 'Ready for review'} - {errors} error(s), {warnings} warning(s)",
           f"`{ctx.branch}` -> `{ctx.base}` · {len(ctx.commits)} commit(s) · {len(ctx.changed_files)} file(s)", ""]
    if findings:
        out += ["| Severity | Rule | Location | Problem | Suggested fix |", "|---|---|---|---|---|"]
        for f in findings:
            esc = lambda s: (s or "").replace("|", "\\|").replace("\n", " ")
            out.append(f"| {f.severity} | {esc(f.rule)} | {esc(f.file)} | {esc(f.message)} | {esc(f.suggestion)} |")
    else:
        out.append("No issue found. ✓")
    if ai_summary:
        out += ["", f"**AI summary:** {ai_summary}"]
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Check a branch against the contribution guidelines before opening a PR.")
    ap.add_argument("--repo", default=".", help="path to the git repository (default: current dir)")
    ap.add_argument("--base", help="base branch the PR targets (default: from config, 'main')")
    ap.add_argument("--title", help="PR title (default: $PR_TITLE or the latest commit subject)")
    ap.add_argument("--body-file", help="file containing the PR description (default: $PR_BODY)")
    ap.add_argument("--config", help="path to .prguard.toml")
    ap.add_argument("--no-ai", action="store_true", help="run deterministic checks only")
    ap.add_argument("--suggest-description", action="store_true", help="write an AI-drafted PR description to PR_DESCRIPTION.md")
    ap.add_argument("--report", help="write a Markdown report to this file")
    ap.add_argument("--json", action="store_true", help="print findings as JSON")
    ap.add_argument("--strict", action="store_true", help="treat warnings as errors")
    ap.add_argument("--init", action="store_true",
                    help="generate .prguard.toml from the project's CONTRIBUTING guidelines (AI, or heuristic with --no-ai)")
    ap.add_argument("--guidelines", help="with --init: path of the guidelines file (default: auto-detected)")
    ap.add_argument("--output", help="with --init: where to write the configuration (default: <repo>/.prguard.toml)")
    ap.add_argument("--force", action="store_true", help="with --init: overwrite an existing configuration")
    args = ap.parse_args(argv)

    started = time.time()
    repo = Path(args.repo).resolve()
    if args.init:
        top = git(repo, "rev-parse", "--show-toplevel", check=False).strip()
        return run_init(Path(top) if top else repo, args.guidelines, not args.no_ai, args.force, args.output)
    try:
        repo = Path(git(repo, "rev-parse", "--show-toplevel").strip())
        config = load_config(repo, args.config)
        body = Path(args.body_file).read_text(encoding="utf-8") if args.body_file else None
        ctx = collect_context(repo, args.base or config["base_branch"], args.title, body, config)
    except (RuntimeError, OSError) as e:
        print(f"PR Guardian: {e}", file=sys.stderr)
        return 2

    findings: list[Finding] = []
    for check in DETERMINISTIC_CHECKS:
        findings += check(ctx)

    ai_summary, suggested = "", ""
    ai_ran = config["ai"]["enabled"] and not args.no_ai
    if ai_ran:
        ai_findings, ai_summary, suggested = run_ai_review(ctx, findings)
        findings += ai_findings

    if args.strict:
        for f in findings:
            if f.severity == "warning":
                f.severity = "error"

    order = {"error": 0, "warning": 1, "info": 2}
    findings.sort(key=lambda f: (f.source != "rule", order[f.severity]))

    if args.json:
        print(json.dumps({"findings": [asdict(f) for f in findings], "ai_summary": ai_summary}, indent=2))
    else:
        print(render_console(findings, ctx, ai_summary, time.time() - started, ai_ran))

    md = render_markdown(findings, ctx, ai_summary)
    if args.report:
        Path(args.report).write_text(md, encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(md)
    if args.suggest_description and suggested:
        Path(repo / "PR_DESCRIPTION.md").write_text(suggested, encoding="utf-8")
        print("\nAI-drafted description written to PR_DESCRIPTION.md - review and edit it before using it.")

    return 1 if any(f.severity == "error" for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
