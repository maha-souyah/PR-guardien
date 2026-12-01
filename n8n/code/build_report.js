// Node "Build report" - merges rule findings with Gemini's findings and decides the verdict.
// Runs after the Gemini review (AI on) or directly after "AI review enabled?" (AI off).
const ctx = $('Rule checks').first().json;
const findings = [...ctx.findings];
let aiSummary = '';
let aiStatus = ctx.ai_skip_reason || '';

if (ctx.run_ai) {
  // The fallback model only runs when the main model failed (free quota exhausted, overload...).
  let res = null;
  let model = ctx.ai_model;
  try { res = $('Gemini review (fallback model)').first().json; model = ctx.ai_fallback_model; } catch (e) { res = null; }
  if (!res) { try { res = $('Gemini review').first().json; } catch (e) { res = null; } }
  if (!res) {
    aiStatus = 'AI review did not run.';
  } else if (res.error) {
    const msg = typeof res.error === 'object' ? (res.error.message || JSON.stringify(res.error)) : String(res.error);
    const code = (/\b([45]\d\d)\b/.exec(msg) || [])[1];
    const quota = code === '429' || /RESOURCE_EXHAUSTED/.test(msg);
    aiStatus = code ? `AI review unavailable (HTTP ${code}${quota ? ', free quota exhausted - resets at midnight Pacific time' : ''}); rule checks only.`
                    : `AI review unavailable (${msg.slice(0, 120)}); rule checks only.`;
  } else {
    const cand = (res.candidates || [])[0] || {};
    const reason = cand.finishReason || 'STOP';
    const text = ((cand.content || {}).parts || []).filter((p) => !p.thought).map((p) => p.text || '').join('');
    if (res.promptFeedback && res.promptFeedback.blockReason) {
      aiStatus = `AI review declined (${res.promptFeedback.blockReason}); rely on the rule checks.`;
    } else if (reason === 'MAX_TOKENS') {
      aiStatus = 'AI review output was truncated (MAX_TOKENS).';
    } else if (reason !== 'STOP' && reason !== 'FINISH_REASON_UNSPECIFIED') {
      aiStatus = `AI review stopped by the model (${reason}); rely on the rule checks.`;
    } else {
      try {
        const data = JSON.parse(text);
        aiSummary = data.summary || '';
        aiStatus = `AI review done (${res.modelVersion || model}${model === ctx.ai_fallback_model ? ', fallback model' : ''}).`;
        for (const f of data.findings || []) {
          // Human in the loop: AI "errors" are advisory unless the project opted in (ai.blocking = true).
          const severity = f.severity === 'error' && !ctx.ai_blocking ? 'warning' : f.severity;
          findings.push({ rule: `ai:${f.guideline}`.slice(0, 60), severity, message: f.message,
            file: f.file || null, suggestion: f.suggestion || null, source: 'ai' });
        }
      } catch (e) {
        aiStatus = 'AI review returned invalid JSON.';
      }
    }
  }
}
if (aiStatus && !aiSummary) findings.push({ rule: 'ai-review', severity: 'info', message: aiStatus, file: null, suggestion: null, source: 'ai' });

const order = { error: 0, warning: 1, info: 2 };
findings.sort((a, b) => (a.source !== 'rule') - (b.source !== 'rule') || order[a.severity] - order[b.severity]);
const errors = findings.filter((f) => f.severity === 'error').length;
const warnings = findings.filter((f) => f.severity === 'warning').length;
const blocked = errors > 0;

const esc = (s) => String(s || '').replace(/\|/g, '\\|').replace(/\n/g, ' ');
const icon = { error: '❌', warning: '⚠️', info: 'ℹ️' };
const lines = [
  '<!-- pr-guardian-report -->',
  '## PR Guardian report',
  `**Verdict:** ${blocked ? '❌ Changes needed' : '✅ Ready for review'} - ${errors} error(s), ${warnings} warning(s)`,
  `\`${ctx.branch}\` → \`${ctx.base}\` · ${ctx.stats.commits} commit(s) · ${ctx.stats.files} file(s) · ${ctx.stats.changed_lines} changed line(s)`,
  '',
];
const table = (rows) => ['| | Rule | Location | Problem | Suggested fix |', '|---|---|---|---|---|',
  ...rows.map((f) => `| ${icon[f.severity]} | ${esc(f.rule)} | ${esc(f.file)} | ${esc(f.message)} | ${esc(f.suggestion)} |`)];
const ruleRows = findings.filter((f) => f.source === 'rule');
const aiRows = findings.filter((f) => f.source === 'ai' && f.rule !== 'ai-review');
lines.push('### Rule checks (deterministic)', ...(ruleRows.length ? table(ruleRows) : ['All rule checks passed. ✅']), '');
lines.push('### AI guideline review (advisory)');
if (aiSummary) lines.push(`> ${aiSummary}`, "", `<sub>${aiStatus}</sub>`, "");
lines.push(...(aiRows.length ? table(aiRows) : [aiStatus || 'No remark.']), '');
lines.push(`<sub>Rules: ${esc(ctx.config_source)}. AI remarks are suggestions - the maintainer decides. ` +
  `Fix the errors and push again: this report is updated automatically.</sub>`);

return [{
  json: {
    owner: ctx.owner, repo: ctx.repo, number: ctx.number, sha: ctx.sha, html_url: ctx.html_url,
    github_api: ctx.github_api,
    verdict: blocked ? 'blocked' : 'ready',
    state: blocked ? 'failure' : 'success',
    description: (blocked ? `Changes needed: ${errors} error(s), ${warnings} warning(s)` : `Ready for review: ${warnings} warning(s)`).slice(0, 140),
    errors, warnings, ai_status: aiStatus, ai_summary: aiSummary,
    findings,
    markdown: lines.join('\n'),
  },
}];
