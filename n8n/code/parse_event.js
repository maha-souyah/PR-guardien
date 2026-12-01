// Node "Parse PR event" - verifies the GitHub signature and keeps only useful PR events.
// Input: the webhook item (headers + body + raw body as binary "data").
const settings = $('Settings').first().json;
const hook = $('GitHub PR webhook').first();
const headers = hook.json.headers || {};
const event = headers['x-github-event'] || '';
const payload = hook.json.body || {};

// 1. Authenticity: GitHub signs the raw body with the webhook secret (HMAC-SHA256).
if (settings.webhook_secret) {
  const crypto = require('crypto');   // needs NODE_FUNCTION_ALLOW_BUILTIN=crypto
  const raw = await this.helpers.getBinaryDataBuffer(0, 'data');
  const expected = 'sha256=' + crypto.createHmac('sha256', settings.webhook_secret).update(raw).digest('hex');
  const received = String(headers['x-hub-signature-256'] || '');
  const valid = received.length === expected.length &&
    crypto.timingSafeEqual(Buffer.from(received), Buffer.from(expected));
  if (!valid) {
    return [{ json: { relevant: false, status: 401, reason: 'Invalid or missing X-Hub-Signature-256' } }];
  }
}

// 2. Relevance: only pull_request events that change the code or the description.
if (event === 'ping') {
  return [{ json: { relevant: false, status: 200, reason: 'pong - webhook is connected' } }];
}
const ACTIONS = ['opened', 'edited', 'synchronize', 'reopened', 'ready_for_review'];
if (event !== 'pull_request' || !ACTIONS.includes(payload.action)) {
  return [{ json: { relevant: false, status: 202, reason: `Ignored event: ${event || 'unknown'}/${payload.action || '-'}` } }];
}

// 3. Extract what the next nodes need.
const pr = payload.pull_request;
return [{
  json: {
    relevant: true,
    ...settings,
    webhook_secret: undefined,          // never propagate the secret
    event: `${event}/${payload.action}`,
    owner: payload.repository.owner.login,
    repo: payload.repository.name,
    number: pr.number,
    sha: pr.head.sha,
    branch: pr.head.ref,
    base: pr.base.ref,
    title: pr.title || '',
    body: pr.body || '',
    author: pr.user ? pr.user.login : '',
    html_url: pr.html_url || '',
  },
}];
