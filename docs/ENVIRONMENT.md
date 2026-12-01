# Technical environment

What PR Guardian runs on, the minimum versions, and the exact versions it was tested with.

## Components and where they run

| Component | Runs on | Runtime |
|---|---|---|
| `pr_guard.py` (CLI, `pre-push` hook, `--init`) | contributor's machine (macOS, Linux, Windows with Git Bash/WSL) | Python + Git |
| GitHub Action `.github/workflows/pr-guardian.yml` | GitHub-hosted runner `ubuntu-latest` | Python 3.12 (`actions/setup-python`) |
| n8n workflow `n8n/pr-guardian.workflow.json` | an n8n instance: n8n Cloud, or self-hosted (Docker) reachable from GitHub over HTTPS | n8n's own Node.js |
| Gemini | Gemini API (`https://generativelanguage.googleapis.com`), free tier | SaaS |
| GitHub | GitHub REST API (`https://api.github.com`) + webhooks | SaaS |

## Minimum versions

| Tool | Minimum | Why |
|---|---|---|
| Python | 3.10 (3.11+ recommended) | `tomllib` (reading `.prguard.toml`) is built in from 3.11; on 3.10 install `tomli`. No other package: Gemini is called with `urllib` |
| Git | 2.x | `merge-base`, `diff --numstat --find-renames`, hooks |
| n8n | 2.x or later (tested 3.4.1) | `publish:workflow`, Code node v2, HTTP Request v4.2, Webhook v2, If v2.2, Set v3.4 |
| Docker | any recent version | only for self-hosted n8n and for `tests/e2e/n8n_e2e.sh` |
| Shell | POSIX `sh` | `hooks/pre-push`, `hooks/install_hook.sh`, `demo/run_demo.sh`, `tests/e2e/n8n_e2e.sh` |

## Tested configuration (2026-12-01)

| Item | Version |
|---|---|
| OS | macOS 26.7.3 (Apple Silicon) |
| Python | 3.14.7 |
| Git | 2.54.0 |
| Docker | 29.8.2 (OrbStack) |
| n8n | 3.4.1 (image `docker.n8n.io/n8nio/n8n:latest`) |
| Gemini models | `gemini-3.8-flash`, fallbacks `gemini-3.6-flash` then `gemini-3.5-flash-lite` (all on the free tier), endpoint `v1beta/models/{model}:generateContent` |
| GitHub REST API | version header `X-GitHub-Api-Version: 2022-11-28` |
| Google Chrome + Node.js 20 (`puppeteer-core`) | only to re-render `docs/diagrams/architecture.png` with Excalidraw (`cd docs/diagrams && npm install && npm run render`) |

Results on this configuration: 28/28 unit tests, `demo/run_demo.sh` (with and without AI),
`tests/e2e/n8n_e2e.sh` 21/21 checks.

## Network requirements

| From | To | Port | Needed for |
|---|---|---|---|
| contributor machine / n8n / runner | `generativelanguage.googleapis.com` | 443 | AI review, AI `--init` (optional) |
| n8n | `api.github.com` | 443 | reading the PR, posting status and comment |
| GitHub (`hookshot`) | n8n webhook URL | 443 | delivering `pull_request` events: n8n must have a **public HTTPS URL** (n8n Cloud, reverse proxy, or a tunnel such as `cloudflared` / `ngrok` for a test) |

## n8n instance settings (environment variables)

| Variable | Value | Why |
|---|---|---|
| `NODE_FUNCTION_ALLOW_BUILTIN` | `crypto` | the Code node *Parse PR event* uses Node's `crypto` to verify the webhook HMAC signature (required when `webhook_secret` is set) |
| `WEBHOOK_URL` | `https://<public-host>/` | so n8n shows and registers the public webhook URL (self-hosted behind a proxy/tunnel) |
| `N8N_ENCRYPTION_KEY` | a long random string, kept safe | encrypts stored credentials; the same key is needed to move the n8n database to another machine |
| `GENERIC_TIMEZONE` | e.g. `Europe/Paris` | timestamps of executions |

Example (self-hosted, Docker):

```bash
docker run -d --name n8n -p 5678:5678 \
  -e NODE_FUNCTION_ALLOW_BUILTIN=crypto \
  -e WEBHOOK_URL=https://n8n.example.org/ \
  -e N8N_ENCRYPTION_KEY="$(openssl rand -hex 24)" \
  -v n8n_data:/home/node/.n8n docker.n8n.io/n8nio/n8n:latest
```

On **n8n Cloud** built-in modules may be restricted: if `require('crypto')` is refused, leave `webhook_secret`
empty (signature check off) and keep the webhook URL private, or self-host.
