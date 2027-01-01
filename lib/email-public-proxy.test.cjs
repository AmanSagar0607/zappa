const test = require('node:test');
const assert = require('node:assert/strict');
const ts = require('typescript');
const fs = require('node:fs');
const code = ts.transpileModule(fs.readFileSync(__dirname + '/email-public-proxy.ts', 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const output = {};
new Function('exports', code)(output);
const token = 'a'.repeat(64);

test('public invite and unsubscribe proxies reject malformed tokens without reaching backend', async () => {
  for (const flow of ['invitation', 'unsubscribe']) {
    for (const value of ['', '../admin', 'g'.repeat(64), 'a'.repeat(65)]) {
      const response = await output.forwardPublicEmail(new Request(`https://www.zappa.in/api/waitlist/${flow}?token=${encodeURIComponent(value)}`, { method: flow === 'invitation' ? 'GET' : 'POST' }), flow);
      assert.equal(response.status, 422);
    }
  }
});

test('unsubscribe supports a scanner-safe explicit POST and does not require an account or Origin', async () => {
  const oldBackend = process.env.BACKEND_URL, oldFetch = global.fetch;
  process.env.BACKEND_URL = 'https://backend.example';
  global.fetch = async (url, options) => {
    assert.equal(String(url), `https://backend.example/api/waitlist/unsubscribe?token=${token}`);
    assert.equal(options.method, 'POST');
    assert.equal(options.headers.authorization, undefined);
    assert.equal(options.cache, 'no-store');
    return Response.json({ unsubscribed: true });
  };
  try {
    const response = await output.forwardPublicEmail(new Request(`https://www.zappa.in/api/waitlist/unsubscribe?token=${token}`, { method: 'POST', body: 'List-Unsubscribe=One-Click' }), 'unsubscribe');
    assert.equal(response.status, 200);
    assert.match(response.headers.get('cache-control'), /private, no-store/);
    assert.equal(response.headers.get('referrer-policy'), 'no-referrer');
  } finally { global.fetch = oldFetch; if (oldBackend === undefined) delete process.env.BACKEND_URL; else process.env.BACKEND_URL = oldBackend; }
});

test('support accepts only same-origin bounded enquiries with explicit reply consent', async () => {
  const make = (body, origin = 'https://www.zappa.in') => new Request('https://www.zappa.in/api/support', { method: 'POST', headers: { origin }, body });
  const payload = { email: 'customer@example.test', subject: 'Help', message: 'Please help with setup.', consent: true, website: '' };
  assert.equal((await output.forwardPublicEmail(make(JSON.stringify(payload), 'https://evil.example'), 'support')).status, 403);
  assert.equal((await output.forwardPublicEmail(make(JSON.stringify({ ...payload, consent: false })), 'support')).status, 422);
  assert.equal((await output.forwardPublicEmail(make(JSON.stringify({ ...payload, to: 'another@example.test' })), 'support')).status, 422);
  assert.equal((await output.forwardPublicEmail(make('x'.repeat(8193)), 'support')).status, 413);
  const oldBackend = process.env.BACKEND_URL, oldFetch = global.fetch;
  process.env.BACKEND_URL = 'https://backend.example';
  global.fetch = async (url, options) => {
    assert.equal(String(url), 'https://backend.example/api/support');
    assert.equal(options.headers.origin, 'https://www.zappa.in');
    assert.deepEqual(JSON.parse(options.body), payload);
    return Response.json({ detail: 'Please wait before trying again' }, { status: 429, headers: { 'Retry-After': '60' } });
  };
  try {
    const response = await output.forwardPublicEmail(make(JSON.stringify(payload)), 'support');
    assert.equal(response.status, 429);
    assert.equal(response.headers.get('retry-after'), '60');
  } finally { global.fetch = oldFetch; if (oldBackend === undefined) delete process.env.BACKEND_URL; else process.env.BACKEND_URL = oldBackend; }
});
