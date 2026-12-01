"""Unit tests for PR Guardian. Run: python3 -m unittest discover tests -v"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import pr_guard  # noqa: E402


def sh(repo, *cmd):
    subprocess.run(cmd, cwd=repo, check=True, capture_output=True)


class RepoTestCase(unittest.TestCase):
    """Creates a throw-away git repo with a 'main' branch for each test."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        sh(self.repo, "git", "init", "-q", "-b", "main")
        sh(self.repo, "git", "config", "user.email", "t@t.t")
        sh(self.repo, "git", "config", "user.name", "T")
        (self.repo / "README.md").write_text("demo\n")
        (self.repo / "CHANGELOG.md").write_text("# Changelog\n\n## [Unreleased]\n")
        sh(self.repo, "git", "add", ".")
        sh(self.repo, "git", "commit", "-q", "-m", "chore: init")

    def tearDown(self):
        self.tmp.cleanup()

    def commit(self, files: dict, message: str):
        for name, content in files.items():
            p = self.repo / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content)
        sh(self.repo, "git", "add", ".")
        sh(self.repo, "git", "commit", "-q", "-m", message)

    def run_checks(self, title=None, body=""):
        ctx = pr_guard.collect_context(self.repo, "main", title, body, pr_guard.DEFAULT_CONFIG)
        findings = []
        for check in pr_guard.DETERMINISTIC_CHECKS:
            findings += check(ctx)
        return findings

    @staticmethod
    def rules(findings, severity="error"):
        return {f.rule for f in findings if f.severity == severity}


GOOD_BODY = "## Summary\nAdds a helper that does a thing.\n\n## How to test\nRun the unit tests.\n\n## Related issue\nCloses #1\n"


class TestCompliantBranch(RepoTestCase):
    def test_clean_branch_has_no_errors(self):
        sh(self.repo, "git", "switch", "-q", "-c", "feat/add-helper")
        self.commit({"src/helper.py": 'def helper():\n    """Help."""\n    return 1\n',
                     "tests/test_helper.py": "def test_helper():\n    assert True\n",
                     "CHANGELOG.md": "# Changelog\n\n## [Unreleased]\n- helper\n"},
                    "feat(core): add helper")
        findings = self.run_checks("feat(core): add helper", GOOD_BODY)
        self.assertEqual(self.rules(findings), set(), findings)


class TestViolations(RepoTestCase):
    def test_bad_branch_name(self):
        sh(self.repo, "git", "switch", "-q", "-c", "MyBranch")
        self.commit({"docs/a.md": "x\n"}, "docs: add a")
        self.assertIn("branch-name", self.rules(self.run_checks(body=GOOD_BODY)))

    def test_working_on_main(self):
        self.assertIn("branch-name", self.rules(self.run_checks(body=GOOD_BODY)))

    def test_bad_commit_message_and_wip(self):
        sh(self.repo, "git", "switch", "-q", "-c", "fix/bug")
        self.commit({"docs/a.md": "x\n"}, "WIP fixed stuff")
        findings = self.run_checks("fix: bug", GOOD_BODY)
        msgs = [f.message for f in findings if f.rule == "commit-message"]
        self.assertTrue(any("Conventional" in m for m in msgs))
        self.assertTrue(any("'wip'" in m for m in msgs))

    def test_missing_tests_and_changelog(self):
        sh(self.repo, "git", "switch", "-q", "-c", "feat/no-tests")
        self.commit({"src/x.py": "def x():\n    return 1\n"}, "feat: add x")
        rules = self.rules(self.run_checks("feat: add x", GOOD_BODY))
        self.assertIn("tests", rules)
        self.assertIn("changelog", rules)

    def test_secret_and_env_file(self):
        sh(self.repo, "git", "switch", "-q", "-c", "chore/config")
        self.commit({"config.py": 'API_KEY = "abcd1234efgh5678"\n', ".env": "X=1\n"}, "chore: add config")
        rules = self.rules(self.run_checks("chore: add config", GOOD_BODY))
        self.assertIn("secret", rules)
        self.assertIn("forbidden-file", rules)

    def test_pr_description_sections(self):
        sh(self.repo, "git", "switch", "-q", "-c", "docs/readme")
        self.commit({"docs/a.md": "x\n"}, "docs: add a")
        findings = self.run_checks("docs: add a", "Some description without the template sections at all, but long enough.")
        self.assertIn("pr-description", self.rules(findings))

    def test_debug_and_todo_are_warnings(self):
        sh(self.repo, "git", "switch", "-q", "-c", "fix/debug")
        self.commit({"app/main.js": "console.log('x');\n// TODO fix later\n",
                     "tests/main.test.js": "test('x', () => {});\n",
                     "CHANGELOG.md": "# Changelog\n- x\n"}, "fix: debug")
        warnings = self.rules(self.run_checks("fix: debug", GOOD_BODY), "warning")
        self.assertIn("debug-code", warnings)
        self.assertIn("todo", warnings)

    def test_merge_commit_detected(self):
        sh(self.repo, "git", "switch", "-q", "-c", "docs/merge")
        self.commit({"docs/a.md": "x\n"}, "docs: add a")
        sh(self.repo, "git", "switch", "-q", "main")
        self.commit({"docs/b.md": "y\n"}, "docs: add b")
        sh(self.repo, "git", "switch", "-q", "docs/merge")
        sh(self.repo, "git", "merge", "-q", "--no-edit", "--no-ff", "main")
        self.assertIn("history", self.rules(self.run_checks("docs: add a", GOOD_BODY)))


class TestHelpers(unittest.TestCase):
    def test_parse_added_lines_numbers(self):
        diff = "+++ b/f.py\n@@ -1,2 +1,3 @@\n a\n+b\n c\n+d\n"
        self.assertEqual(pr_guard.parse_added_lines(diff), {"f.py": [(2, "b"), (4, "d")]})

    def test_ai_prompt_includes_guidelines_and_diff(self):
        ctx = pr_guard.Context(ROOT, "main", "feat/x", [("a1", "feat: x")], [], [], {}, {},
                               "DIFF-CONTENT", "feat: x", "", pr_guard.DEFAULT_CONFIG)
        prompt = pr_guard.build_ai_prompt(ctx, "RULE 1.1", [])
        self.assertIn("RULE 1.1", prompt)
        self.assertIn("DIFF-CONTENT", prompt)
        self.assertNotIn("{{", prompt)

    def test_ai_review_without_key_is_skipped_not_crashing(self):
        ctx = pr_guard.Context(ROOT, "main", "feat/x", [("a1", "feat: x")], [], [], {}, {},
                               "DIFF", "feat: x", "", pr_guard.DEFAULT_CONFIG)
        saved = {k: os.environ.pop(k, None) for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY")}
        try:
            findings, _, _ = pr_guard.run_ai_review(ctx, [])
        finally:
            os.environ.update({k: v for k, v in saved.items() if v})
        self.assertEqual(findings[0].severity, "info")
        self.assertIn("skipped", findings[0].message)

    def test_ai_errors_are_advisory_by_default(self):
        self.assertFalse(pr_guard.DEFAULT_CONFIG["ai"]["blocking"])


class TestOptionalRules(RepoTestCase):
    def test_tests_and_changelog_can_be_disabled(self):
        cfg = pr_guard.deep_merge(pr_guard.DEFAULT_CONFIG, {"tests": {"required": False}, "changelog": {"required_for": []}})
        sh(self.repo, "git", "switch", "-q", "-c", "feat/no-tests")
        self.commit({"src/app.py": "VALUE = 1\n"}, "feat: add value")
        ctx = pr_guard.collect_context(self.repo, "main", None, GOOD_BODY, cfg)
        rules = self.rules(pr_guard.check_tests_and_changelog(ctx))
        self.assertNotIn("tests", rules)
        self.assertNotIn("changelog", rules)

    def test_changelog_star_means_every_change(self):
        cfg = pr_guard.deep_merge(pr_guard.DEFAULT_CONFIG, {"changelog": {"file": "CHANGES.md", "required_for": ["*"]}})
        sh(self.repo, "git", "switch", "-q", "-c", "feature/docs")
        self.commit({"docs/a.md": "x\n"}, "Update the docs")
        ctx = pr_guard.collect_context(self.repo, "main", None, GOOD_BODY, cfg)
        self.assertIn("changelog", self.rules(pr_guard.check_tests_and_changelog(ctx)))


OTHER_GUIDELINES = (ROOT / "examples" / "other-project" / "CONTRIBUTING.md").read_text()


class TestInit(unittest.TestCase):
    """--init turns any project's guidelines into a valid .prguard.toml."""

    def generate(self, text):
        settings = pr_guard.heuristic_settings(text)
        config = pr_guard.settings_to_config(settings, "CONTRIBUTING.md")
        rendered = pr_guard.render_toml(config, settings, "heuristic")
        return settings, pr_guard.validate_config_text(rendered)

    def test_own_guidelines_match_hand_written_config(self):
        _, cfg = self.generate((ROOT / "CONTRIBUTING.md").read_text())
        self.assertEqual(cfg["base_branch"], "main")
        self.assertRegex("feat/add-login-form", cfg["branch"]["pattern"])
        self.assertNotRegex("quick-changes", cfg["branch"]["pattern"])
        self.assertRegex("fix(auth): handle expired token", cfg["commits"]["pattern"])
        self.assertNotRegex("Fixed things", cfg["commits"]["pattern"])
        self.assertEqual(cfg["pull_request"]["required_sections"], ["## Summary", "## How to test", "## Related issue"])
        self.assertFalse(cfg["commits"]["allow_merge_commits"])
        self.assertTrue(cfg["tests"]["required"])
        self.assertEqual(cfg["changelog"]["required_for"], ["feat", "fix", "perf"])

    def test_transfer_to_a_project_with_other_conventions(self):
        _, cfg = self.generate(OTHER_GUIDELINES)
        self.assertEqual(cfg["base_branch"], "master")
        self.assertRegex("feature/csv-export", cfg["branch"]["pattern"])
        self.assertRegex("bugfix/null-date", cfg["branch"]["pattern"])
        self.assertNotRegex("feat/csv-export", cfg["branch"]["pattern"])
        self.assertRegex("Add CSV export button", cfg["commits"]["pattern"])   # no Conventional Commits here
        self.assertEqual(cfg["commits"]["max_subject_length"], 50)
        self.assertTrue(cfg["commits"]["allow_merge_commits"])
        self.assertEqual(cfg["pull_request"]["required_sections"], ["### Description", "### Checklist"])
        self.assertEqual(cfg["changelog"], {"file": "CHANGES.md", "required_for": ["*"]})
        self.assertEqual(cfg["size"]["max_file_kb"], 2048)

    def test_unmentioned_rules_are_relaxed(self):
        _, cfg = self.generate("# Contributing\n\nBe nice. Open a pull request.\n")
        self.assertEqual(cfg["branch"]["pattern"], r"^\S+$")
        self.assertEqual(cfg["pull_request"]["required_sections"], [])
        self.assertFalse(cfg["tests"]["required"])
        self.assertEqual(cfg["changelog"]["required_for"], [])
        self.assertEqual(cfg["commits"]["forbidden_words"], [])

    def test_ai_settings_shape_is_accepted(self):
        settings = pr_guard.heuristic_settings(OTHER_GUIDELINES)
        self.assertEqual(set(settings), set(pr_guard.INIT_SCHEMA["required"]))

    def test_run_init_writes_file_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d)
            (repo / ".github").mkdir()
            (repo / ".github" / "CONTRIBUTING.md").write_text(OTHER_GUIDELINES)
            self.assertEqual(pr_guard.run_init(repo, None, use_ai=False, force=False, output=None), 0)
            text = (repo / ".prguard.toml").read_text()
            self.assertIn('guidelines_file = ".github/CONTRIBUTING.md"', text)
            self.assertIn("# >", text)                                 # evidence quoted for the reviewer
            self.assertEqual(pr_guard.run_init(repo, None, use_ai=False, force=False, output=None), 2)

    def test_find_guidelines_in_github_folder(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d)
            self.assertIsNone(pr_guard.find_guidelines(repo))
            (repo / ".github").mkdir()
            (repo / ".github" / "CONTRIBUTING.md").write_text("x")
            self.assertEqual(pr_guard.find_guidelines(repo, "CONTRIBUTING.md").name, "CONTRIBUTING.md")


class FakeHTTP:
    """Replaces urllib's urlopen: answers each call from a script of (status, body) per model."""

    def __init__(self, script):
        self.script, self.calls = script, []

    def __call__(self, req, timeout=None):
        import io
        import json as _json
        import urllib.error
        model = req.full_url.split("/models/")[1].split(":")[0]
        self.calls.append((model, _json.loads(req.data), dict(req.header_items())))
        status, body = self.script[model].pop(0) if isinstance(self.script[model], list) else self.script[model]
        data = _json.dumps(body).encode()
        if status != 200:
            raise urllib.error.HTTPError(req.full_url, status, "err", {}, io.BytesIO(data))
        return io.BytesIO(data)


def answer(obj, thought=False):
    import json as _json
    parts = ([{"text": "thinking...", "thought": True}] if thought else []) + [{"text": _json.dumps(obj)}]
    return 200, {"candidates": [{"content": {"parts": parts}, "finishReason": "STOP"}]}


QUOTA = (429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "quota",
                         "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "3s"}]}})
AI = {"model": "main-flash", "fallback_models": ["other-flash", "x-flash-lite"], "max_retry_wait": 20}


class TestGeminiClient(unittest.TestCase):
    def setUp(self):
        self.saved = os.environ.get("GEMINI_API_KEY")
        os.environ["GEMINI_API_KEY"] = "test-key"

    def tearDown(self):
        if self.saved is None:
            os.environ.pop("GEMINI_API_KEY", None)
        else:
            os.environ["GEMINI_API_KEY"] = self.saved

    def call(self, script, sleeps=None):
        http = FakeHTTP(script)
        out = pr_guard.call_gemini(AI, "sys", "prompt", {"type": "object"}, opener=http,
                                   sleep=(sleeps.append if sleeps is not None else lambda s: None))
        return out, http

    def test_request_shape_and_thought_parts_skipped(self):
        (data, reason, _, model), http = self.call({"main-flash": answer({"ok": 1}, thought=True)})
        self.assertEqual((data, model), ({"ok": 1}, "main-flash"))
        _, body, headers = http.calls[0]
        self.assertEqual(headers.get("X-goog-api-key"), "test-key")
        self.assertEqual(body["generationConfig"]["responseMimeType"], "application/json")
        self.assertEqual(body["generationConfig"]["responseJsonSchema"], {"type": "object"})
        self.assertEqual(body["systemInstruction"]["parts"][0]["text"], "sys")

    def test_free_quota_exhausted_falls_back_to_next_model(self):
        sleeps = []
        (data, _, _, model), http = self.call({"main-flash": [QUOTA, QUOTA], "other-flash": [QUOTA, QUOTA],
                                               "x-flash-lite": answer({"ok": 2})}, sleeps)
        self.assertEqual((data, model), ({"ok": 2}, "x-flash-lite"))
        self.assertEqual(sleeps, [3.0, 3.0])                  # waited the delay Google asked for, once per model
        self.assertEqual([m for m, _, _ in http.calls], ["main-flash", "main-flash", "other-flash", "other-flash", "x-flash-lite"])

    def test_all_models_down_is_reported_not_raised(self):
        down = (503, {"error": {"code": 503, "status": "UNAVAILABLE"}})
        (data, reason, level, _), _ = self.call({m: [down, down] for m in ("main-flash", "other-flash", "x-flash-lite")})
        self.assertIsNone(data)
        self.assertEqual(level, "warning")
        self.assertIn("HTTP 503", reason)

    def test_quota_message_mentions_reset(self):
        (data, reason, _, _), _ = self.call({m: [QUOTA, QUOTA] for m in ("main-flash", "other-flash", "x-flash-lite")})
        self.assertIn("free quota", reason)

    def test_invalid_key_stops_at_once(self):
        bad = (400, {"error": {"code": 400, "status": "INVALID_ARGUMENT", "message": "API key not valid."}})
        (data, reason, level, _), http = self.call({"main-flash": bad})
        self.assertEqual(level, "info")
        self.assertEqual(len(http.calls), 1)

    def test_missing_key(self):
        os.environ.pop("GEMINI_API_KEY")
        (data, reason, level, _), http = self.call({})
        self.assertIn("GEMINI_API_KEY", reason)
        self.assertEqual(http.calls, [])

    def test_truncated_or_blocked_answers(self):
        self.assertIn("MAX_TOKENS", pr_guard.parse_gemini_response(
            {"candidates": [{"content": {"parts": [{"text": "{"}]}, "finishReason": "MAX_TOKENS"}]})[1])
        self.assertIn("SAFETY", pr_guard.parse_gemini_response({"promptFeedback": {"blockReason": "SAFETY"}})[1])


if __name__ == "__main__":
    unittest.main()
