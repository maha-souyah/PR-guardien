# Changelog

## [Unreleased]

## [1.1.0] - 2026-12-01
### Added
- `--init`: generates `.prguard.toml` from any project's guidelines (Gemini extraction with structured output,
  or offline regex extraction), with the guideline quote of each setting; the file is validated before writing.
- n8n workflow (`n8n/pr-guardian.workflow.json`): GitHub webhook with HMAC check, rule checks, Gemini review,
  commit status and a single PR comment updated on each push; answers 202 at once.
- Offline end-to-end test of the workflow (`tests/e2e/n8n_e2e.sh`) with fake GitHub and Gemini APIs.
- Documentation: tutorial, environment, dependencies, credentials registry, architecture diagram.
### Changed
- AI provider: the Gemini API (free tier) replaces Claude. No SDK needed (`urllib`); on quota exhaustion
  (HTTP 429) the next free model is used (`gemini-3.8-flash` → `gemini-3.6-flash` → `gemini-3.5-flash-lite`).
- Guidelines are also found in `.github/CONTRIBUTING.md` and `docs/CONTRIBUTING.md`.
- `tests.required = false` and `changelog.required_for = []` / `["*"]` let a project disable or generalise these rules.

## [1.0.0] - 2026-11-15
### Added
- Deterministic checks: branch, commits, PR title/description, size, tests, changelog, secrets, forbidden files, debug code, TODOs, merge commits.
- AI guideline review with Claude (structured JSON output, advisory by default).
- Pre-push hook, GitHub Action, Markdown report, AI-drafted PR description.
