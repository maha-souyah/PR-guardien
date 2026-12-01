# Tutorial - reproduce PR Guardian step by step

Goal: a peer can rebuild the whole automation on a new machine, without asking the author. Every step gives the
command to run and the result you should see. Git/GitHub terms are defined in the README glossary.

| Part | What you get | Accounts needed | Time |
|---|---|---|---|
| [A](#part-a--check-the-installation-offline) | Everything verified offline: unit tests, CLI demo, n8n workflow end to end | none | 10 min |
| [B](#part-b--protect-a-real-github-repository-with-n8n) | n8n checks every Pull Request of a real GitHub repository | GitHub, Google (free Gemini key) | 30 min |
| [C](#part-c--check-before-pushing-local-hook) | Contributors are checked before they push | Google (free Gemini key, optional) | 5 min |
| [D](#part-d--adapt-to-another-project---init) | The rules of any other project, generated from its `CONTRIBUTING.md` | Google (free Gemini key, optional) | 5 min |

---

## 1. Problem

Contributors to a project must follow its `CONTRIBUTING.md`: branch names, commit message format, tests,
changelog, PR template, no secrets. Missed rules are found by maintainers during review, by hand, with the same
comments every time, and the contributor waits for that feedback. PR Guardian checks these rules automatically:
deterministic rules for everything that can be checked exactly, and Gemini for the rules written in natural
language (naming, documentation, scope). The maintainer keeps the final decision.

## 2. Tools

| Tool | Role |
|---|---|
| Python 3.10+ and Git | CLI `pr_guard.py`: rule checks, AI review, `--init`, `pre-push` hook |
| n8n (self-hosted with Docker, or n8n Cloud) | server-side workflow triggered by GitHub |
| Gemini API, free tier (`gemini-3.8-flash`, fallbacks `gemini-3.6-flash`, `gemini-3.5-flash-lite`) | AI review and AI configuration extraction |
| GitHub REST API + webhooks | reads the PR, publishes the status and the report comment |
| Docker | runs n8n locally and the offline end-to-end test |

## 3. Prerequisites

- macOS, Linux or Windows (WSL). Python ≥ 3.10 (`python3 --version`), Git (`git --version`), Docker
  (`docker info`) for parts A and B.
- Part B: a GitHub account with a repository you administer, a Google account for a free Gemini API key (no credit card), and an
  n8n URL that GitHub can reach (n8n Cloud, a server, or a tunnel - see step B2).
- The project folder `pr-guardian/` (copy or clone it). All commands below are run from inside it unless stated.

---

## Part A - check the installation (offline)

**A1. Python environment**

```bash
cd pr-guardian
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Expected: no error. Nothing is installed on Python 3.11+ (the Gemini API is called with the standard library).

**A2. Unit tests**

```bash
.venv/bin/python -m unittest discover tests -v
```

Expected last lines: `Ran 28 tests ... OK`.

**A3. CLI demonstration (rule checks)**

```bash
./demo/run_demo.sh --no-ai
```

The script builds a sample repository with two branches and runs PR Guardian on both. Expected:

- branch `feat/add-discount` → `READY FOR PR  0 error(s)`
- branch `quick-changes` → `BLOCKED  8 error(s), 4 warning(s)`: branch name, two non-conventional commits, a
  "WIP" commit, the PR title, missing tests, the `.env` file and a (fake) Google API key committed in `src/settings.py`.

**A4. n8n workflow end to end (Docker)**

```bash
./tests/e2e/n8n_e2e.sh
```

What it does: it starts fake GitHub and Gemini APIs (`tests/e2e/mock_services.py`) and a temporary n8n container on
port 5679. It imports `n8n/pr-guardian.workflow.json` with two fake credentials, publishes it, then sends 8
webhooks signed like GitHub's (including a free-quota-exhausted case where the fallback model must answer).
Expected last line: `ALL CHECKS PASSED` (21 checks).
To look at the executions in the n8n editor afterwards: `KEEP=1 ./tests/e2e/n8n_e2e.sh`, then open
<http://localhost:5679> and create the local owner account. Stop it with `docker rm -f prg-n8n-e2e`.

If A1-A4 pass, the code works on your machine. Parts B-D connect it to real services.

---

## Part B - protect a real GitHub repository with n8n

**B1. Start n8n**

Self-hosted (Docker):

```bash
docker run -d --name n8n -p 5678:5678 \
  -e NODE_FUNCTION_ALLOW_BUILTIN=crypto \
  -e N8N_ENCRYPTION_KEY="$(openssl rand -hex 24)" \
  -e WEBHOOK_URL=https://YOUR-PUBLIC-URL/ \
  -v n8n_data:/home/node/.n8n docker.n8n.io/n8nio/n8n:latest
```

Open <http://localhost:5678> and create the owner account. `NODE_FUNCTION_ALLOW_BUILTIN=crypto` is **required**:
the workflow uses it to verify GitHub's signature. On n8n Cloud, skip this step.

**B2. Give n8n a public HTTPS URL** (self-hosted only)

GitHub must be able to call n8n. For a test, a tunnel is enough:

```bash
cloudflared tunnel --url http://localhost:5678      # prints https://<random>.trycloudflare.com
```

Re-create the container of B1 with `WEBHOOK_URL=https://<random>.trycloudflare.com/`. For permanent use, put
n8n behind a reverse proxy with a real domain.

**B3. Create the two credentials**

In n8n → *Credentials* → *Add credential* → **Header Auth**. The names must match exactly, because the
imported nodes look the credentials up by name. Full details and token rights are in
[CREDENTIALS.md](CREDENTIALS.md).

| Credential name | Name field | Value field |
|---|---|---|
| `GitHub token (PR Guardian)` | `Authorization` | `Bearer github_pat_...`: fine-grained token with *Contents: Read*, *Pull requests: Read and write*, *Commit statuses: Read and write* on the repository |
| `Gemini API key (PR Guardian)` | `x-goog-api-key` | `AIza...`: free key from <https://aistudio.google.com/apikey> |

**B4. Import and configure the workflow**

1. *Workflows* → *Add workflow* → menu **⋯** → **Import from file** → `n8n/pr-guardian.workflow.json`.
2. Open each HTTP node that shows a credential warning and select the credential of B3 (only needed if the
   names differ).
3. Open the **Settings** node:
   - `webhook_secret`: paste the output of `openssl rand -hex 32` (keep it for B6);
   - `ai_model`, `ai_fallback_model`, `ai_enabled`, `ai_blocking`: keep the defaults for a first run.
4. Save, then **Publish** (top right). The webhook is now live.
5. Open the **GitHub PR webhook** node and copy the **Production URL**:
   `https://<your-n8n>/webhook/pr-guardian`.

**B5. Put the rules in the repository**

In the GitHub repository to protect, on its default branch:

- a `CONTRIBUTING.md` (keep yours, or start from `pr-guardian/CONTRIBUTING.md`);
- a `.prguard.toml`, generated from that file in step D1 (or copied from `pr-guardian/.prguard.toml`);
- optional: `.github/pull_request_template.md` with the sections your guidelines require.

The workflow reads both files from the PR's **base** branch, so a PR cannot change the rules it is checked
against.

**B6. Create the GitHub webhook**

Repository → *Settings* → *Webhooks* → *Add webhook*:

| Field | Value |
|---|---|
| Payload URL | the Production URL of B4 |
| Content type | `application/json` (**not** `x-www-form-urlencoded`) |
| Secret | the same value as `webhook_secret` |
| Which events | *Let me select individual events* → only **Pull requests** |

Save. GitHub sends a `ping`: in *Recent Deliveries* it must show **200** and `pong - webhook is connected`.

**B7. Test with a real Pull Request**

```bash
git switch -c quick-test
echo 'print("debug")' >> app.py
git commit -am "WIP stuff" && git push -u origin quick-test
```

Open a PR from `quick-test` with the title `update`. Within a minute you should see:

- in *Recent Deliveries*: **202** `{"status":"accepted", ...}`, delivered immediately;
- on the PR: a red check **PR Guardian - Changes needed: N error(s)**;
- a comment **PR Guardian report** with one table for the rule checks and one for the AI review.

Rename the branch, fix the commits and the title, then push again: the same comment is **updated** and the check
turns green. In n8n → *Executions* you can open each run and inspect every node's input and output.

**B8. (Optional) Make the check mandatory**

Repository → *Settings* → *Branches* → add a branch protection rule (or ruleset) for `main` → *Require status
checks to pass* → select **PR Guardian**. A PR with rule errors can then no longer be merged. AI remarks never
block unless `ai.blocking = true`.

---

## Part C - check before pushing (local hook)

```bash
export GEMINI_API_KEY="AIza..."              # optional (AI review), free key; never commit it
cd /path/to/your-repo
/path/to/pr-guardian/hooks/install_hook.sh .        # prints: ✓ PR Guardian pre-push hook installed
```

From now on `git push` runs the checks first. Exit code 1 blocks the push and the terminal lists each problem with
a suggested fix. Emergency bypass: `git push --no-verify`. Manual run with a planned PR title and description:

```bash
python3 /path/to/pr-guardian/pr_guard.py --title "feat(cart): add discount" --body-file pr.md
python3 /path/to/pr-guardian/pr_guard.py --suggest-description   # Gemini drafts PR_DESCRIPTION.md from the diff
```

---

## Part D - adapt to another project (`--init`)

**D1. Generate the rules from the project's guidelines**

```bash
cd /path/to/other-project                      # contains CONTRIBUTING.md (or .github/CONTRIBUTING.md)
python3 /path/to/pr-guardian/pr_guard.py --init          # Gemini extraction (needs GEMINI_API_KEY)
python3 /path/to/pr-guardian/pr_guard.py --init --no-ai  # offline regex extraction
```

Try it on the bundled example with other conventions (`master` branch, `feature/` and `bugfix/` prefixes, no
Conventional Commits, `CHANGES.md` for every change):

```bash
mkdir /tmp/orbit && cp examples/other-project/CONTRIBUTING.md /tmp/orbit/
.venv/bin/python pr_guard.py --init --no-ai --repo /tmp/orbit && cat /tmp/orbit/.prguard.toml
```

Expected summary: `branch pattern : ^(feature|bugfix)/...`, `commit pattern : ^\S.*`,
`PR sections : ### Description, ### Checklist`, `changelog for: ['*']`.

**D2. Review the file - human in the loop**

Each setting is preceded by the sentence of the guidelines it comes from (`# > ...`). Check them, adjust what is
wrong, then commit `.prguard.toml`. Rules that the guidelines do not mention are relaxed, never invented. With
the AI method, the rules that cannot be encoded as settings are listed at the end of the file; the AI review
covers them.

---

## 4. Configuration reference

- Rules: `.prguard.toml` in the repository (all keys optional; defaults in `DEFAULT_CONFIG` of `pr_guard.py`).
- n8n: the **Settings** node (`docs/CREDENTIALS.md` → Variables).
- Environment variables: `docs/CREDENTIALS.md` → Environment variables; n8n instance: `docs/ENVIRONMENT.md`.

## 5. Input

| Entry point | Input |
|---|---|
| n8n | GitHub `pull_request` webhook (JSON: repository, PR number, head SHA, branch, base, title, body) + data fetched from the GitHub API: commits, changed files with patch, `CONTRIBUTING.md`, `.prguard.toml` |
| CLI / hook | the local repository: current branch, commits and diff since the merge base with the base branch; PR title (`--title`, else the last commit subject) and description (`--body-file` / `PR_DESCRIPTION.md`) |
| `--init` | the project's guidelines file |

## 6. Prompts

Two prompts, both with a JSON schema imposed through structured output (`generationConfig.responseMimeType = application/json` + `responseJsonSchema`). The model can
only answer with that structure.

| Prompt | File | Information given to the model | Expected output |
|---|---|---|---|
| Review | `prompts/review_prompt.md` | the guidelines, branch, PR title and description, commit subjects, the issues **already found** by the rule checks (so they are not repeated), the diff (explicitly marked if truncated) | `{summary, findings[{guideline, severity, file, message, suggestion}], suggested_description}` |
| Init | `prompts/init_prompt.md` | the guidelines | settings (branch types, commit convention, sections, limits, tests, changelog...) + `evidence` (quotes) + `ai_only_rules` |

System prompt of the review: *"You are a meticulous open-source maintainer. You review a change against the
project's CONTRIBUTING guidelines BEFORE the pull request is opened. Only report real, specific violations of the
guidelines, citing the guideline."* The review prompt forbids invented rules and asks for the guideline number of
each finding. It also states that finding nothing is a valid answer.

The n8n workflow uses exactly the same review prompt and schema; `n8n/build_workflow.py` injects them.

## 7. Workflow

See [diagrams/architecture.png](diagrams/architecture.png). The n8n chain:

1. **GitHub PR webhook** (trigger) → **Settings** → **Parse PR event**: HMAC signature check, keeps
   `pull_request` opened / edited / synchronize / reopened / ready_for_review → **Relevant PR event?**
   - no → **Respond: ignored** (401 bad signature, 200 ping, 202 other event)
   - yes → **Respond: accepted** (202 at once, because GitHub stops waiting after 10 s)
2. **Get PR commits** → **Get PR files** → **Get guidelines** → **Get .prguard.toml** (GitHub REST API)
3. **Rule checks** (deterministic, JavaScript port of `pr_guard.py`) → **AI review enabled?** → **Gemini review**
   (free tier) → **Try fallback model?** (on 429 quota / 5xx / 404) → **Gemini review (fallback model)** →
   **Build report**: merges the findings, makes AI findings advisory, sets the verdict
   and writes the Markdown report.
4. **Set commit status** → **Find previous report** → **Prepare comment** → **Report already posted?** →
   **Update PR comment** / **Create PR comment**.

Deterministic operations: everything except the Gemini review. Validations: webhook signature, event filter,
rule checks, JSON schema of the AI answer, and (in `--init`) TOML parsing and regex compilation before
writing. Human intervention: the maintainer reviews `.prguard.toml`, reads the report and decides to merge.
The contributor fixes the reported problems.

## 8. Output

- **On GitHub**: a commit status `PR Guardian` (`success` / `failure`, with an `N error(s), M warning(s)`
  description) and a single PR comment `PR Guardian report`, updated on each push.
- **CLI**: a coloured terminal report, exit code `0` / `1` / `2`, optional `--report report.md`, `--json`,
  `PR_DESCRIPTION.md`.
- **`--init`**: `.prguard.toml` with the guideline quotes.

## 9. Common errors

| Symptom | Cause | Fix |
|---|---|---|
| GitHub delivery **401** `Invalid or missing X-Hub-Signature-256` | secret different in GitHub and in *Settings*, or content type is form-encoded | same secret on both sides; content type `application/json` |
| n8n error in *Parse PR event*: `Module 'crypto' is disallowed` / `Cannot find module` | `NODE_FUNCTION_ALLOW_BUILTIN=crypto` missing | add it to the n8n container and restart; or leave `webhook_secret` empty (test only) |
| GitHub delivery **404** | workflow not published, or the *test* URL was used | publish; use the **Production URL** (`/webhook/`, not `/webhook-test/`) |
| GitHub delivery *timed out* | old workflow version that replied only at the end | use the current workflow: it replies 202 immediately |
| *Get PR commits* → 401 / 404 | missing or wrong GitHub token, or token without access to this repository | check the credential value starts with `Bearer `; give the token access to the repository |
| *Set commit status* → 403 `Resource not accessible by personal access token` | token lacks *Commit statuses: write* (or *Pull requests: write* for the comment) | edit the token permissions |
| Report says `AI review unavailable (HTTP 400/403...)` | wrong Gemini key, or header name is not `x-goog-api-key` | fix the *Gemini API key* credential (test it with the `curl` of CREDENTIALS.md → C1) |
| Report says `AI review unavailable (HTTP 429, free quota exhausted...)` | the free daily quota of both models is used up | wait for the reset (midnight Pacific time), or set other free models in *Settings* (`ai_model`, `ai_fallback_model`); the rule checks keep working meanwhile |
| Report says `AI review unavailable (HTTP 404...)` | model name not available (Google renames models) | list your models with the `curl` of CREDENTIALS.md → C1 and set `ai_model` / `ai_fallback_model` |
| Report says `AI review skipped: CONTRIBUTING.md not found` | no guidelines file on the base branch, or different path | add the file, or set `guidelines_path` |
| Everything is checked with the defaults | no `.prguard.toml` on the base branch | commit it (Part D) |
| CLI: `Base branch 'main' not found` | the base branch is called differently or is not fetched | `--base master`, or `git fetch origin main` |
| CLI: `No module named 'tomllib'` | Python 3.10 | `pip install tomli` |
| CLI: every file looks changed in the Action | shallow clone | `fetch-depth: 0` in `actions/checkout` |
| Hook does not run | not executable | `chmod +x .git/hooks/pre-push` |

## 10. Troubleshooting method

1. **Is the webhook delivered?** GitHub → repository → *Settings* → *Webhooks* → *Recent Deliveries*: response
   code and body for each delivery. *Redeliver* resends the same event after a fix.
2. **Where did it stop?** n8n → *Executions*: the failing node is red. Open it to see its input, output and error.
   The *Rule checks* output shows the findings and the exact request prepared for Gemini.
3. **Reproduce offline.** `KEEP=1 ./tests/e2e/n8n_e2e.sh` runs the same workflow against fake services.
   `tests/e2e/mock_calls.jsonl` lists every call the workflow made. `touch tests/e2e/.quota_exhausted` simulates a used-up free quota, `touch tests/e2e/.gemini_down` a Gemini
   outage.
4. **Send a test event by hand** (signed like GitHub):
   `python3 n8n/send_test_event.py --url https://<n8n>/webhook/pr-guardian --secret <secret> --event ping`.
5. **Check a credential outside n8n** with `curl` (see `CREDENTIALS.md` → C2 step 3).
6. **Rule or AI?** Rule findings are deterministic: the same input always gives the same result, and the
   configuration explains it. AI findings carry the guideline they cite. If one is wrong, the maintainer ignores
   it; AI findings do not block by default.

## 11. Modifying the workflow

The Code nodes are written in `n8n/code/*.js` and the prompt in `prompts/review_prompt.md`. After a change:

```bash
python3 n8n/build_workflow.py     # regenerates n8n/pr-guardian.workflow.json
./tests/e2e/n8n_e2e.sh                 # must still print ALL CHECKS PASSED
```

Then re-import the JSON in n8n. Small edits can also be made directly in the n8n editor and exported with
*⋯ → Download*.
