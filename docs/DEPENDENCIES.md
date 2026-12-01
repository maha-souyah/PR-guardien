# Dependencies

PR Guardian keeps its dependencies minimal: the rule checks use only the Python standard library, so the tool
also works offline and without any package installed.

## Python (CLI, hook, `--init`, GitHub Action)

Declared in `requirements.txt`; install with `pip install -r requirements.txt` (a virtual environment is
recommended: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`).

| Package | Version | Required? | Used for |
|---|---|---|---|
| *(none for the AI)* | - | - | The Gemini API is called over HTTPS with `urllib` (`call_gemini`), so the AI review and the AI `--init` need no package, only a `GEMINI_API_KEY`. |
| `tomli` | `>=2.0` | only on Python 3.10 | reading `.prguard.toml` (Python 3.11+ has `tomllib` built in) |

Standard library modules used: `argparse`, `dataclasses`, `fnmatch`, `json`, `re`, `subprocess`, `tomllib`,
`pathlib`, `time`, `os`, `sys`, `urllib`. Test and demo scripts also use `unittest`, `tempfile`, `http.server`, `hmac`,
`hashlib`, `urllib`.

## System tools

| Tool | Required by | Notes |
|---|---|---|
| `git` | CLI, hook, demo | called through `subprocess` |
| POSIX `sh` | `hooks/pre-push`, `hooks/install_hook.sh`, `demo/run_demo.sh`, `tests/e2e/n8n_e2e.sh` | |
| Docker | `tests/e2e/n8n_e2e.sh`, self-hosted n8n | not needed for the CLI |
| `curl` | `tests/e2e/n8n_e2e.sh` (n8n health check) | |
| Node.js + `puppeteer-core` (`docs/diagrams/package.json`) + Google Chrome | `docs/diagrams/render_excalidraw.mjs` | only to redraw the architecture diagram with the Excalidraw library |

## n8n workflow

No community node and no npm package: only n8n's built-in nodes.

| Node type | Version | Nodes |
|---|---|---|
| `n8n-nodes-base.webhook` | 2 | GitHub PR webhook (raw body kept for the signature) |
| `n8n-nodes-base.set` | 3.4 | Settings |
| `n8n-nodes-base.code` (JavaScript) | 2 | Parse PR event, Rule checks, Build report, Prepare comment |
| `n8n-nodes-base.if` | 2.2 | Relevant PR event?, AI review enabled?, Report already posted? |
| `n8n-nodes-base.httpRequest` | 4.2 | 4 GitHub reads, Gemini review + fallback model, Set commit status, 3 comment calls |
| `n8n-nodes-base.respondToWebhook` | 1.1 | Respond: ignored, Respond: report |
| `n8n-nodes-base.stickyNote` | 1 | documentation on the canvas |

Built-in Node.js module: `crypto` (HMAC-SHA256 check). It must be allowed with
`NODE_FUNCTION_ALLOW_BUILTIN=crypto`.

## External services (APIs)

| Service | Endpoints used | Used by |
|---|---|---|
| Gemini API (free tier) | `POST /v1beta/models/{model}:generateContent` | CLI (`urllib`), n8n (HTTP Request) |
| GitHub REST API | `GET /repos/{o}/{r}/pulls/{n}/commits`, `GET .../pulls/{n}/files`, `GET .../contents/{path}?ref=`, `POST .../statuses/{sha}`, `GET/POST .../issues/{n}/comments`, `PATCH .../issues/comments/{id}` | n8n |
| GitHub webhooks | event `pull_request` | trigger of the n8n workflow |

## Single source of truth between the CLI and n8n

The n8n workflow sends Gemini the **same prompt** (`prompts/review_prompt.md`) with the **same JSON schema**
(`pr_guard.AI_SCHEMA`) as the CLI: `n8n/build_workflow.py` injects them into the *Rule checks* Code node. The rule
checks are a JavaScript port of the Python ones (`n8n/code/rule_checks.js`). `tests/e2e/n8n_e2e.sh` checks that they
detect the same violations on the same sample PR.
