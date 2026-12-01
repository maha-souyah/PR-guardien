# Credentials and variables registry

Every secret, identifier and variable PR Guardian uses: which service it is for, what type of identifier is
needed, the minimum rights, where it is stored, and how to create it on a new machine.

**Rule:** no secret is ever written in the repository, in `.prguard.toml` or in the exported workflow JSON.
The exported workflow only references credentials **by name**; they must be re-created on each n8n instance.

## 1. Credentials

| # | Service | Identifier type | Minimum rights | Used by | Stored in | Required? |
|---|---|---|---|---|---|---|
| C1 | Gemini API (Google AI Studio) | API key `AIza...`, sent as header `x-goog-api-key` | a key of a Google Cloud project on the **free tier** (no billing needed) | n8n nodes *Gemini review* and *Gemini review (fallback model)*; CLI (`GEMINI_API_KEY`); GitHub Action (secret) | n8n credential *Gemini API key (PR Guardian)*; shell environment; GitHub Actions secret | optional: without it, rule checks only |
| C2 | GitHub REST API | fine-grained personal access token `github_pat_...` (or classic `ghp_...`), sent as header `Authorization: Bearer ...` | see the table below | n8n GitHub HTTP nodes (read PR, write status and comment) | n8n credential *GitHub token (PR Guardian)* | yes, for n8n |
| C3 | GitHub webhook | shared secret (random string) | n/a: proves that a request really comes from GitHub (HMAC-SHA256 signature `X-Hub-Signature-256`) | n8n node *Parse PR event* | GitHub webhook settings **and** `webhook_secret` in the n8n *Settings* node | strongly recommended |
| C4 | n8n | `N8N_ENCRYPTION_KEY` (random string) | n/a: encrypts the credentials stored by n8n | self-hosted n8n | n8n environment / `~/.n8n/config` | self-hosted only |

### Rights of the GitHub token (C2)

Fine-grained token → *Repository access*: **only** the repositories to protect. *Repository permissions*:

| Permission | Level | Why |
|---|---|---|
| Metadata | Read | mandatory (added automatically) |
| Contents | Read | `GET /contents/CONTRIBUTING.md` and `/contents/.prguard.toml` on the base branch |
| Pull requests | Read and write | `GET /pulls/{n}/commits`, `GET /pulls/{n}/files`; create and update the report comment on the PR |
| Commit statuses | Read and write | `POST /statuses/{sha}` (the green/red `PR Guardian` check) |

Classic token alternative: scope `public_repo` (public repositories) or `repo` (private ones). This is broader,
so prefer the fine-grained token. For an organisation, a GitHub App with the same permissions is the cleaner
long-term option, because it is not tied to a person.

The CLI and the hook need **no** GitHub credential: they only use local `git`.
The GitHub Action uses no token either (`permissions: contents: read`).

## 2. Variables

### n8n - *Settings* node (edit after import)

| Variable | Default | Meaning |
|---|---|---|
| `github_api` | `https://api.github.com` | GitHub API base URL (GitHub Enterprise: `https://<host>/api/v3`) |
| `gemini_api` | `https://generativelanguage.googleapis.com/v1beta` | Gemini API base URL |
| `ai_model` | `gemini-3.8-flash` | main model of the review (free tier) |
| `ai_fallback_model` | `gemini-3.5-flash-lite` | model used when the main one answers 429 (free quota used up), 5xx or 404 |
| `ai_enabled` | `true` | `false` = rule checks only |
| `ai_blocking` | `false` | `true` = AI "error" findings also fail the check (overridden by `ai.blocking` in the repository's `.prguard.toml`) |
| `guidelines_path` | `CONTRIBUTING.md` | path of the guidelines in the repository |
| `config_path` | `.prguard.toml` | path of the rules configuration in the repository |
| `max_diff_chars` | `60000` | diff size sent to Gemini before explicit truncation (small requests suit the free tier) |
| `webhook_secret` | *(empty)* | secret C3. Empty = signature not checked (test only) |

### Environment variables

| Variable | Component | Meaning |
|---|---|---|
| `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) | CLI, Action | credential C1 |
| `GEMINI_BASE_URL` | CLI | other API endpoint (used by the offline tests with `tests/e2e/mock_services.py`) |
| `PR_TITLE`, `PR_BODY` | CLI, Action | PR title / description when not given with `--title` / `--body-file` |
| `GITHUB_HEAD_REF`, `GITHUB_STEP_SUMMARY` | Action (set by GitHub) | branch name of the PR; file that receives the Markdown report |
| `PR_GUARD_PATH`, `PR_GUARD_PYTHON` | `pre-push` hook | location of `pr_guard.py` / Python interpreter to use |
| `NO_COLOR` | CLI | disable colours |
| `NODE_FUNCTION_ALLOW_BUILTIN=crypto` | n8n | allow the HMAC check in the Code node |
| `WEBHOOK_URL`, `N8N_ENCRYPTION_KEY`, `GENERIC_TIMEZONE` | n8n | see `docs/ENVIRONMENT.md` |

## 3. Creating the connections on a new machine

### C1 - Gemini API key (free)

1. Sign in with a Google account at <https://aistudio.google.com/apikey> → **Create API key** → choose (or let
   it create) a Google Cloud project. No credit card is needed: the project stays on the **free tier**. Copy the
   key (`AIza...`).
2. **n8n:** *Credentials* → *Add credential* → type **Header Auth**:
   - Credential name: `Gemini API key (PR Guardian)` (exactly this name, so the imported nodes find it)
   - Name: `x-goog-api-key`
   - Value: `AIza...`
3. **CLI:** `export GEMINI_API_KEY="AIza..."` (in `~/.zshrc` / `~/.bashrc`, never in the repository).
4. **GitHub Action:** repository → *Settings* → *Secrets and variables* → *Actions* → *New repository secret*
   `GEMINI_API_KEY`.
5. Test: `curl -H "x-goog-api-key: $GEMINI_API_KEY" https://generativelanguage.googleapis.com/v1beta/models`
   lists the models the key can use.

**Free tier - what to know**

- Limits (requests per minute / per day, tokens per minute) are set **per project and per model** and can
  change. The current values are shown in AI Studio → *Rate limit*. Daily quotas reset at midnight Pacific time.
- When a model's quota is used up, Gemini answers `429 RESOURCE_EXHAUSTED`. PR Guardian waits the delay Google
  suggests (if it is 20 s or less), then switches to the next free model: `gemini-3.8-flash` → `gemini-3.6-flash`
  → `gemini-3.5-flash-lite` in the CLI, and main → fallback model in n8n. If no model answers, the rule checks
  still give the verdict; nothing is blocked by the AI.
- One review = one request. A demo with a dozen pushes stays well inside a daily free quota.
- On the free tier, Google states that content sent **may be used to improve its products**. Use it for public
  or demo repositories; for private code, enable billing on the project (paid tier: content not used).

### C2 - GitHub token

1. GitHub → avatar → *Settings* → *Developer settings* → *Personal access tokens* → *Fine-grained tokens* →
   **Generate new token**. Set an expiration date, the resource owner (you or the organisation), *Only select
   repositories*, and the four permissions of the table above. Copy the token.
2. **n8n:** *Credentials* → *Add credential* → type **Header Auth**:
   - Credential name: `GitHub token (PR Guardian)`
   - Name: `Authorization`
   - Value: `Bearer github_pat_...` (the word `Bearer`, a space, then the token)
3. Test: run `curl -H "Authorization: Bearer github_pat_..." https://api.github.com/repos/<owner>/<repo>`.
   HTTP 200 means the token can read the repository.

### C3 - Webhook secret

1. Generate it: `openssl rand -hex 32`.
2. n8n: open the workflow → *Settings* node → `webhook_secret` = the value → save → **Publish**.
3. GitHub: repository → *Settings* → *Webhooks* → *Add webhook*:
   - Payload URL: `https://<n8n-host>/webhook/pr-guardian` (the *Production URL* of the *GitHub PR webhook* node)
   - Content type: **`application/json`**
   - Secret: the same value
   - Events: *Let me select individual events* → only **Pull requests**
   - Active: checked.
4. GitHub sends a `ping` right away: *Recent Deliveries* must show **200** with `pong - webhook is connected`.

### C4 - n8n encryption key (self-hosted)

Set `N8N_ENCRYPTION_KEY` before the first start and store it in a password manager. To move an existing n8n
to a new machine, copy the n8n data volume **and** reuse the same key. Otherwise re-create C1 and C2 by hand,
which is the recommended way: `n8n export:credentials --decrypted` writes secrets in clear text.

## 4. Rotation and revocation

| Credential | When | How |
|---|---|---|
| C1 | leak, team change, every 90 days | AI Studio → *API keys* → delete the key → create a new one → update the n8n credential / env / Actions secret |
| C2 | at expiration (fine-grained tokens expire) or leak | regenerate → update the n8n credential |
| C3 | leak | new value in GitHub **and** in the *Settings* node at the same time; until both match, deliveries are rejected with 401 |

PR Guardian itself flags committed secrets: the rule `secret` detects Google (Gemini), Anthropic, GitHub, AWS and Slack keys,
private keys and hard-coded passwords in the diff, and suggests rotating them.
