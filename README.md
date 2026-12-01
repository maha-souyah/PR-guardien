# PR Guardian

**Automatic check of a project's contribution guidelines, before a Pull Request is opened and on every Pull Request.**

Open-source projects describe their rules in a `CONTRIBUTING.md` file: branch names, commit message format,
tests, changelog, PR description template, no secrets... Contributors often miss some of them. Maintainers then
write the same review comments again and again, and the contributor waits hours or days for that feedback.

PR Guardian reads the project's guidelines and checks a contribution against them automatically:

- **on the contributor's machine**, in a git `pre-push` hook, so problems are fixed before anything is public;
- **on the server**, with an **n8n workflow** triggered by GitHub on every Pull Request. It posts a red or green
  check and a report comment;
- **for any project**: `pr_guard.py --init` turns that project's `CONTRIBUTING.md` into the configuration file
  that drives the checks.

![architecture](docs/diagrams/architecture.png)

> Drawn with Excalidraw. Editable source: `docs/diagrams/architecture.excalidraw` (open it at <https://excalidraw.com> →
> menu → Open). Before/after process diagram: `docs/diagrams/pr-guardian-workflow.excalidraw`.

## Glossary (Git / GitHub terms)

| Term | Meaning |
|---|---|
| Branch | Separate line of commits in a repository. A contribution is developed on its own branch. |
| Commit | Recorded set of changes with a message; the first line is the *subject*. |
| Pull Request (PR) | Request on GitHub to merge a branch into the main branch, where maintainers review it. |
| Base branch | The branch the PR targets (`main`, `master`...). |
| Push | Sending local commits to the remote repository (GitHub). |
| Hook | Script run by Git at a given moment; `pre-push` runs before a push and can cancel it. |
| Webhook | HTTP request that GitHub sends to a URL when an event happens (e.g. a PR is opened). |
| Commit status | Check result (success/failure) attached by an API to a commit and shown on the PR. |
| CI / GitHub Action | Job run automatically by GitHub on its servers when an event happens. |

## How it works

| Layer | What it checks | Blocks? |
|---|---|---|
| 1. Rule checks (deterministic) | branch name · commit message format · no WIP / merge commits · PR title · required PR sections · size · tests updated · changelog updated · secrets · forbidden files (`.env`, keys...) · large files · debug code · TODO without issue | **yes** (errors) |
| 2. AI review (Gemini API, free tier: `gemini-3.8-flash`, fallback models when a free quota is used up) | reads `CONTRIBUTING.md` + the diff and reports what rules cannot express: naming, docstrings, mixed unrelated changes, description that does not match the code. Structured JSON output. | no, advisory (configurable: `ai.blocking`) |

The rules come from the project itself: `CONTRIBUTING.md` (read by the AI) and `.prguard.toml` (read by the rule
checks). `--init` generates `.prguard.toml` from `CONTRIBUTING.md`. If the AI is unavailable (no key, network
error, overload), the rule checks still run and produce a verdict. The maintainer always takes the final decision.

| Entry point | Trigger | Where the result goes |
|---|---|---|
| `pr_guard.py` CLI / `pre-push` hook | `git push` (or manual run) | terminal report, exit code 1 blocks the push |
| n8n workflow (`n8n/pr-guardian.workflow.json`) | GitHub webhook `pull_request` | commit status `PR Guardian` + one PR comment (kept up to date) |
| GitHub Action (`.github/workflows/pr-guardian.yml`) | `pull_request` | job result + job summary (alternative to n8n) |

## Quick start (5 minutes, no account needed)

```bash
cd pr-guardian
python3 -m unittest discover tests -v      # 28 unit tests
./demo/run_demo.sh --no-ai                 # CLI on a sample repo: one compliant branch, one non-compliant branch
./tests/e2e/n8n_e2e.sh                          # n8n workflow end to end in Docker, with fake GitHub + Gemini APIs
```

`n8n_e2e.sh` starts a temporary n8n container, imports the workflow, sends 8 signed webhooks
(non-compliant PR, new push, compliant PR, free quota exhausted, Gemini unavailable, forged signature, other event,
ping) and checks 21 assertions on the answers and on the calls made to GitHub and Gemini.

## Installation and usage

The full step-by-step guide is in **[docs/TUTORIAL.md](docs/TUTORIAL.md)**. Summary:

### 1. Generate the configuration of a project (`--init`)

```bash
# Python 3.10+ ; no package to install on Python 3.11+ (3.10: pip install tomli)
export GEMINI_API_KEY="AIza..."              # free key: https://aistudio.google.com/apikey (optional)
cd my-repo
python3 ../pr-guardian/pr_guard.py --init     # writes .prguard.toml - review it, then commit it
```

Each generated setting is preceded by the guideline sentence it comes from (`# > ...`). The file is parsed and
every regular expression compiled before it is written. Rules that are not mentioned in the guidelines are relaxed
instead of invented.

### 2. Check locally before opening the PR

```bash
python3 ../pr-guardian/pr_guard.py --title "feat(cart): add discount" --body-file pr.md
../pr-guardian/hooks/install_hook.sh .              # from now on, every `git push` is checked
```

### 3. Check every PR on the server with n8n

1. Import `n8n/pr-guardian.workflow.json` in n8n (Workflows → Import from file).
2. Create the two credentials (GitHub token, Gemini API key) - see [docs/CREDENTIALS.md](docs/CREDENTIALS.md).
3. Set `webhook_secret` in the **Settings** node, publish the workflow.
4. In the GitHub repository: Settings → Webhooks → Add webhook → URL `https://<n8n-host>/webhook/pr-guardian`,
   content type `application/json`, same secret, event **Pull requests**.

### CLI options

| Option | Effect |
|---|---|
| `--init` | generate `.prguard.toml` from the guidelines (`--no-ai` = regex extractor, `--force` = overwrite, `--guidelines PATH`, `--output PATH`) |
| `--base main` | branch the PR will target |
| `--title "..."` / `--body-file pr.md` | PR title / description (default: last commit, `$PR_TITLE`, `$PR_BODY`) |
| `--no-ai` | rule checks only (offline, free) |
| `--suggest-description` | AI drafts `PR_DESCRIPTION.md` from the diff - review it before use |
| `--report report.md` | Markdown report (also added to the GitHub job summary) |
| `--json` | machine-readable output |
| `--strict` | warnings become errors |

Exit codes: `0` ready for PR · `1` blocked · `2` tool error. Bypass the hook in an emergency: `git push --no-verify`.

## Configuration (`.prguard.toml`)

Base branch, guidelines file, branch pattern, commit pattern and rules, required PR sections, size limits,
tests (`required`, globs), changelog (`file`, `required_for`: commit types, `["*"]` = always, `[]` = never),
forbidden files, AI model / fallback models / `blocking`. Every key is optional; defaults are in `DEFAULT_CONFIG` in
`pr_guard.py`. The n8n workflow reads the same file from the PR's **base** branch, so a contributor cannot relax
the rules in their own PR.

## Documentation

| Document | Content |
|---|---|
| [docs/TUTORIAL.md](docs/TUTORIAL.md) | step-by-step guide to reproduce the automation on a new machine |
| [docs/ENVIRONMENT.md](docs/ENVIRONMENT.md) | technical environment (OS, runtimes, versions tested) |
| [docs/DEPENDENCIES.md](docs/DEPENDENCIES.md) | dependencies of each component and why they are needed |
| [docs/CREDENTIALS.md](docs/CREDENTIALS.md) | credentials and variables registry: services, identifier types, rights, setup steps |
| [docs/diagrams/architecture.png](docs/diagrams/architecture.png) | architecture: trigger → processing → AI → integrations → result |

## Project layout

```
pr-guardian/
├── README.md                      this file: overview, installation, usage
├── CHANGELOG.md                   version history
├── requirements.txt               Python dependencies (none on Python 3.11+)
├── pr_guard.py                    THE TOOL: rule checks + Gemini review + --init + reports
├── CONTRIBUTING.md                example guidelines (also the rules of this repository)
├── .prguard.toml                  the rules configuration matching CONTRIBUTING.md
├── prompts/
│   ├── review_prompt.md           prompt of the Gemini review (shared by the CLI and n8n)
│   └── init_prompt.md             prompt of the AI configuration extraction (--init)
├── hooks/
│   ├── pre-push                   git hook that runs pr_guard.py before each push
│   └── install_hook.sh            installs the hook in a repository
├── n8n/
│   ├── pr-guardian.workflow.json  THE n8n WORKFLOW (export of n8n 3.4.1) - import this file
│   ├── code/*.js                  source of the 4 Code nodes
│   ├── build_workflow.py          rebuilds the workflow JSON from code/ and prompts/
│   └── send_test_event.py         sends a signed GitHub webhook to n8n (testing, troubleshooting)
├── .github/
│   ├── workflows/pr-guardian.yml  GitHub Action (alternative server-side runner)
│   └── pull_request_template.md   PR template with the required sections
├── examples/other-project/        guidelines with other conventions (transfer test of --init)
├── demo/run_demo.sh               CLI demonstration: one compliant and one non-compliant branch
├── tests/
│   ├── test_pr_guard.py           unit tests (python3 -m unittest discover tests)
│   └── e2e/                       n8n end-to-end test: n8n_e2e.sh, assertions, fake GitHub/Gemini APIs
├── docs/
│   ├── TUTORIAL.md                step-by-step reproduction guide
│   ├── ENVIRONMENT.md             technical environment
│   ├── DEPENDENCIES.md            dependencies
│   ├── CREDENTIALS.md             credentials and variables registry
│   └── diagrams/                  Excalidraw diagrams (.excalidraw source, .png, .svg) and their generators
└── report/                        course report (Guide - Automatisation - PR Guardian)
```

## Limitations

- Secrets in unusual formats (base64, split over lines) are not detected.
- The AI can produce false positives, which is why it does not block by default.
- Very large diffs are truncated for the AI (the prompt says so explicitly).
- n8n reads at most 100 commits and 100 files per PR (one page of the GitHub API). It does not check file sizes,
  because the PR files API does not return them; the local hook does.
