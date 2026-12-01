// Node "Rule checks" - deterministic checks (same rules as pr_guard.py) + the Gemini request.
// Reads the outputs of the previous nodes by name.
const pr = $('Parse PR event').first().json;
const ok = (item) => item && item.json && !item.json.error;

const commitItems = $('Get PR commits').all().filter((i) => ok(i) && i.json.sha);
const fileItems = $('Get PR files').all().filter((i) => ok(i) && i.json.filename);
const guidelinesItem = $('Get guidelines').first();
const configItem = $('Get .prguard.toml').first();
const guidelines = ok(guidelinesItem) && typeof guidelinesItem.json.data === 'string' ? guidelinesItem.json.data : '';
const tomlText = ok(configItem) && typeof configItem.json.data === 'string' ? configItem.json.data : '';

// ------------------------------------------------------------------ configuration
const DEFAULT_CONFIG = {
  branch: { pattern: '^(feat|fix|docs|chore|refactor|test|perf)/[a-z0-9][a-z0-9-]*$' },
  commits: {
    pattern: '^(feat|fix|docs|chore|refactor|test|perf|style|build|ci)(\\([a-z0-9-]+\\))?!?: [a-z].+',
    max_subject_length: 72,
    forbidden_words: ['wip', 'fixup!', 'squash!', 'tmp', 'asdf'],
    allow_merge_commits: false,
  },
  pull_request: { required_sections: ['## Summary', '## How to test', '## Related issue'], min_body_length: 80 },
  size: { max_changed_lines: 400, max_changed_files: 20, max_file_kb: 500 },
  tests: {
    required: true,
    source_globs: ['src/*', 'src/**/*', 'lib/**/*', 'app/**/*'],
    test_globs: ['tests/*', 'tests/**/*', 'test/**/*', '*_test.*', 'test_*.*', '*.test.*', '*.spec.*'],
  },
  changelog: { file: 'CHANGELOG.md', required_for: ['feat', 'fix', 'perf'] },
  forbidden_files: ['.env', '*.pem', '*.key', 'id_rsa*', '*.sqlite', '*.log', '.DS_Store', 'node_modules/*'],
  debug_patterns: ['\\bconsole\\.log\\(', '\\bdebugger;', '\\bpdb\\.set_trace\\(', '\\bbreakpoint\\(\\)', '^\\s*print\\('],
  todo_pattern: '\\b(TODO|FIXME)\\b(?!.*#\\d+)',
  ai: { enabled: true, blocking: false },
};

// Minimal TOML reader: tables, strings, numbers, booleans, (multi-line) arrays - enough for .prguard.toml.
function parseToml(text) {
  const root = {};
  let table = root;
  const lines = text.split(/\r?\n/);
  const strip = (line) => {           // remove a comment that is not inside a string
    let quote = null;
    for (let i = 0; i < line.length; i++) {
      const c = line[i];
      if (quote) { if (c === '\\' && quote === '"') i++; else if (c === quote) quote = null; }
      else if (c === '"' || c === "'") quote = c;
      else if (c === '#') return line.slice(0, i);
    }
    return line;
  };
  const depth = (s) => {
    let d = 0, quote = null;
    for (let i = 0; i < s.length; i++) {
      const c = s[i];
      if (quote) { if (c === '\\' && quote === '"') i++; else if (c === quote) quote = null; }
      else if (c === '"' || c === "'") quote = c;
      else if (c === '[') d++;
      else if (c === ']') d--;
    }
    return d;
  };
  function parseValue(s) {
    let pos = 0;
    const ws = () => { while (pos < s.length && /[\s,]/.test(s[pos])) pos++; };
    function value() {
      ws();
      const c = s[pos];
      if (c === '[') {
        pos++; const arr = [];
        for (;;) { ws(); if (s[pos] === ']') { pos++; return arr; } if (pos >= s.length) throw new Error('unclosed array'); arr.push(value()); }
      }
      if (c === '"') {
        let j = pos + 1;
        while (j < s.length && s[j] !== '"') j += s[j] === '\\' ? 2 : 1;
        const out = JSON.parse(s.slice(pos, j + 1)); pos = j + 1; return out;
      }
      if (c === "'") { const j = s.indexOf("'", pos + 1); const out = s.slice(pos + 1, j); pos = j + 1; return out; }
      const m = /^[^\s,\]]+/.exec(s.slice(pos)); pos += m[0].length;
      if (m[0] === 'true') return true;
      if (m[0] === 'false') return false;
      const n = Number(m[0].replace(/_/g, ''));
      if (Number.isNaN(n)) throw new Error(`unsupported value ${m[0]}`);
      return n;
    }
    return value();
  }
  for (let i = 0; i < lines.length; i++) {
    const line = strip(lines[i]).trim();
    if (!line) continue;
    const header = /^\[([^\[\]]+)\]$/.exec(line);
    if (header) {
      table = root;
      for (const k of header[1].split('.')) { const key = k.trim(); table[key] = table[key] || {}; table = table[key]; }
      continue;
    }
    const kv = /^([A-Za-z0-9_-]+)\s*=\s*(.*)$/.exec(line);
    if (!kv) continue;
    let raw = kv[2];
    while (depth(raw) > 0 && i + 1 < lines.length) raw += ' ' + strip(lines[++i]).trim();
    table[kv[1]] = parseValue(raw.trim());
  }
  return root;
}

function deepMerge(base, over) {
  const out = { ...base };
  for (const [k, v] of Object.entries(over || {})) {
    out[k] = v && typeof v === 'object' && !Array.isArray(v) && typeof out[k] === 'object' && !Array.isArray(out[k])
      ? deepMerge(out[k], v) : v;
  }
  return out;
}

const findings = [];
const add = (rule, severity, message, file = null, suggestion = null, source = 'rule') =>
  findings.push({ rule, severity, message, file, suggestion, source });

let repoConfig = {};
let configSource = 'defaults (no .prguard.toml in the repository)';
if (tomlText) {
  try { repoConfig = parseToml(tomlText); configSource = `${pr.config_path} (branch ${pr.base})`; }
  catch (e) { add('config', 'warning', `${pr.config_path} could not be parsed (${e.message}); defaults were used.`); }
}
const cfg = deepMerge(DEFAULT_CONFIG, repoConfig);

// Python regexes -> JS: "(?i)" prefix becomes the "i" flag.
const rx = (pattern, extra = '') => pattern.startsWith('(?i)') ? new RegExp(pattern.slice(4), 'i' + extra) : new RegExp(pattern, extra);
// Python fnmatch semantics: "*" also matches "/".
const globRx = (g) => new RegExp('^' + g.replace(/[.+^${}()|\\]/g, '\\$&').replace(/\*/g, '.*').replace(/\?/g, '.') + '$');
const matchAny = (path, globs) => {
  const name = path.split('/').pop();
  return globs.some((g) => globRx(g).test(path) || globRx(g).test(name));
};

// ------------------------------------------------------------------ data from GitHub
const commits = commitItems
  .filter((i) => (i.json.parents || []).length <= 1)
  .map((i) => ({ sha: i.json.sha.slice(0, 7), subject: (i.json.commit.message || '').split('\n')[0] }));
const merges = commitItems.filter((i) => (i.json.parents || []).length > 1).map((i) => i.json.sha.slice(0, 7));
const files = fileItems.map((i) => ({
  path: i.json.filename, status: i.json.status, additions: i.json.additions || 0,
  deletions: i.json.deletions || 0, patch: i.json.patch || '',
}));

function addedLines(patch) {     // [lineNumber, text] of the added lines of one file patch
  const out = []; let line = 0;
  for (const l of patch.split('\n')) {
    if (l.startsWith('@@')) { const m = /\+(\d+)/.exec(l); line = m ? Number(m[1]) : 0; }
    else if (l.startsWith('+')) { out.push([line, l.slice(1)]); line++; }
    else if (!l.startsWith('-') && !l.startsWith('\\')) line++;
  }
  return out;
}

// ------------------------------------------------------------------ checks
// Branch
if (['main', 'master', 'develop'].includes(pr.branch)) {
  add('branch-name', 'error', `The PR comes from '${pr.branch}'. Work on a feature branch.`, null, 'git switch -c feat/short-description');
} else if (!rx(cfg.branch.pattern).test(pr.branch)) {
  add('branch-name', 'error', `Branch '${pr.branch}' does not follow the naming convention.`, null, `Expected pattern: ${cfg.branch.pattern}`);
}

// Commits
if (!commits.length && !merges.length) add('commits', 'error', 'No commits in this pull request.');
const commitRx = rx(cfg.commits.pattern);
for (const c of commits) {
  if (!commitRx.test(c.subject)) {
    add('commit-message', 'error', `${c.sha} '${c.subject}' does not follow the commit message convention.`, null,
      "Format: type(scope): lowercase description - e.g. 'fix(auth): handle expired token'");
  }
  if (c.subject.length > cfg.commits.max_subject_length) {
    add('commit-message', 'warning', `${c.sha} subject is ${c.subject.length} chars (max ${cfg.commits.max_subject_length}).`);
  }
  const lowered = c.subject.toLowerCase();
  const word = cfg.commits.forbidden_words.find((w) =>
    new RegExp(`(^|\\W)${w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(\\W|$)`).test(lowered));
  if (word) add('commit-message', 'error', `${c.sha} contains '${word}': squash or reword it before review.`, null, `git rebase -i origin/${pr.base}`);
}
if (merges.length && !cfg.commits.allow_merge_commits) {
  add('history', 'error', `${merges.length} merge commit(s) found in the branch.`, null, `Rebase instead of merging: git rebase origin/${pr.base}`);
}

// PR title / description
if (!commitRx.test(pr.title)) add('pr-title', 'error', `PR title '${pr.title}' does not follow the convention.`, null, "e.g. 'feat(cart): allow coupon codes'");
const body = pr.body.trim();
if (!body) {
  add('pr-description', cfg.pull_request.required_sections.length ? 'error' : 'warning', 'The PR description is empty.', null, 'Use the pull request template.');
} else {
  const missing = cfg.pull_request.required_sections.filter((s) => !body.toLowerCase().includes(s.toLowerCase()));
  if (missing.length) add('pr-description', 'error', `PR description is missing section(s): ${missing.join(', ')}`, null, 'Use .github/pull_request_template.md');
  if (body.length < cfg.pull_request.min_body_length) add('pr-description', 'warning', `PR description is very short (${body.length} chars).`);
}

// Size
const total = files.reduce((n, f) => n + f.additions + f.deletions, 0);
if (total > cfg.size.max_changed_lines) add('pr-size', 'warning', `${total} lines changed (guideline: <= ${cfg.size.max_changed_lines}).`, null, 'Split the work into smaller, focused PRs.');
if (files.length > cfg.size.max_changed_files) add('pr-size', 'warning', `${files.length} files changed (guideline: <= ${cfg.size.max_changed_files}).`);

// Tests and changelog
const present = files.filter((f) => f.status !== 'removed').map((f) => f.path);
const testFiles = present.filter((p) => matchAny(p, cfg.tests.test_globs));
const srcFiles = present.filter((p) => matchAny(p, cfg.tests.source_globs) && !testFiles.includes(p));
if (cfg.tests.required !== false && srcFiles.length && !testFiles.length) {
  add('tests', 'error', `${srcFiles.length} source file(s) changed but no test file was added or updated.`, srcFiles[0], 'Add or update a test that covers the change.');
}
const types = new Set(commits.map((c) => (/^(\w+)/.exec(c.subject) || [])[1]).filter(Boolean));
const requiredFor = new Set(cfg.changelog.required_for);
const matched = [...types].filter((t) => requiredFor.has(t)).sort();
const needsChangelog = matched.length > 0 || (requiredFor.has('*') && commits.length > 0);
if (needsChangelog && !files.some((f) => f.path === cfg.changelog.file)) {
  add('changelog', 'error', `${cfg.changelog.file} was not updated for ${matched.length ? 'a ' + matched.join('/') + ' change' : 'this change'}.`, null,
    `Add an entry for your change in ${cfg.changelog.file}.`);
}

// Content: forbidden files, secrets, debug code, TODOs
const SECRET_PATTERNS = {
  'AWS access key': /AKIA[0-9A-Z]{16}/,
  'Private key': /-----BEGIN (RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----/,
  'Anthropic API key': /sk-ant-[A-Za-z0-9_\-]{20,}/,
  'Google API key': /\bAIza[0-9A-Za-z_\-]{35}\b/,
  'OpenAI-style key': /\bsk-[A-Za-z0-9]{32,}\b/,
  'GitHub token': /\bgh[pousr]_[A-Za-z0-9]{36,}\b/,
  'Slack token': /\bxox[abpr]-[A-Za-z0-9-]{10,}/,
  'Hard-coded password/secret': /\b(password|passwd|secret|api_?key|token)\b\s*[:=]\s*['"][^'"\s]{8,}['"]/i,
};
const debugRx = cfg.debug_patterns.map((p) => rx(p));
const todoRx = rx(cfg.todo_pattern);
for (const f of files) {
  if (f.status === 'removed') continue;
  if (matchAny(f.path, cfg.forbidden_files)) add('forbidden-file', 'error', 'This file must never be committed.', f.path, `git rm --cached ${f.path} and add it to .gitignore`);
  const isTest = matchAny(f.path, cfg.tests.test_globs);
  const isDoc = /\.(md|txt|rst)$/.test(f.path);
  for (const [line, text] of addedLines(f.patch)) {
    const label = Object.keys(SECRET_PATTERNS).find((k) => SECRET_PATTERNS[k].test(text));
    if (label) add('secret', 'error', `Possible ${label} committed.`, `${f.path}:${line}`, 'Remove it, rotate the credential, and load it from an environment variable.');
    if (!isTest && !isDoc && debugRx.some((r) => r.test(text))) add('debug-code', 'warning', `Debug statement left in code: \`${text.trim().slice(0, 60)}\``, `${f.path}:${line}`, 'Remove it or use the project logger.');
    if (!isDoc && todoRx.test(text)) add('todo', 'warning', 'TODO/FIXME without an issue reference.', `${f.path}:${line}`, "Reference an issue, e.g. 'TODO(#123): ...'");
  }
}

// ------------------------------------------------------------------ Gemini request (AI layer)
// The prompt, schema and system prompt are injected from prompts/review_prompt.md by build_workflow.py.
const REVIEW_PROMPT = __REVIEW_PROMPT__;
const AI_SCHEMA = __AI_SCHEMA__;
const REVIEW_SYSTEM = __REVIEW_SYSTEM__;

let diff = files.map((f) => `diff --git a/${f.path} b/${f.path}\n--- a/${f.path}\n+++ b/${f.path}\n${f.patch || '(binary or too large: no patch)'}`).join('\n');
const maxChars = Number(pr.max_diff_chars) || 60000;
if (diff.length > maxChars) diff = diff.slice(0, maxChars) + '\n\n[... DIFF TRUNCATED - only the first part is shown ...]';
const already = findings.map((f) => `- [${f.rule}] ${f.message}`).join('\n') || '- none';
const prompt = REVIEW_PROMPT
  .split('{{GUIDELINES}}').join(guidelines)
  .split('{{BRANCH}}').join(pr.branch)
  .split('{{TITLE}}').join(pr.title || '(none)')
  .split('{{BODY}}').join(pr.body || '(empty)')
  .split('{{COMMITS}}').join(commits.map((c) => `- ${c.subject}`).join('\n') || '- none')
  .split('{{ALREADY_FOUND}}').join(already)
  .split('{{DIFF}}').join(diff);

const aiEnabled = pr.ai_enabled === true && cfg.ai.enabled !== false;
let aiSkipReason = '';
if (!aiEnabled) aiSkipReason = 'AI review disabled (Settings or .prguard.toml)';
else if (!guidelines) aiSkipReason = `AI review skipped: ${pr.guidelines_path} not found on ${pr.base}`;

return [{
  json: {
    ...pr,
    config_source: configSource,
    ai_blocking: typeof repoConfig.ai?.blocking === 'boolean' ? repoConfig.ai.blocking : pr.ai_blocking === true,
    run_ai: !aiSkipReason,
    ai_skip_reason: aiSkipReason,
    stats: { commits: commits.length + merges.length, files: files.length, changed_lines: total },
    findings,
    ai_request: {      // Gemini generateContent body, JSON-schema constrained answer
      systemInstruction: { parts: [{ text: REVIEW_SYSTEM }] },
      contents: [{ role: 'user', parts: [{ text: prompt }] }],
      generationConfig: { responseMimeType: 'application/json', responseJsonSchema: AI_SCHEMA, maxOutputTokens: 16384 },
    },
  },
}];
