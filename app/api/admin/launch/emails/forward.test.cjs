const test = require('node:test');
const assert = require('node:assert/strict');
const ts = require('typescript');
const fs = require('node:fs');
const code = ts.transpileModule(fs.readFileSync(__dirname + '/forward.ts', 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
let session = { userId: 'owner', getToken: async () => 'verified-admin-token' };
const output = {};
new Function('require', 'exports', code)(() => ({ auth: async () => session }), output);
const id = 'd2bbd0c0-c7b4-44c4-aad8-c5d10d1c84be';
const request = (body, origin = 'https://www.zappa.in') => new Request('https://www.zappa.in/api/admin/launch/emails/preview', { method: 'POST', headers: { origin, 'content-type': 'application/json' }, body });

test('email mutations reject cross-origin, anonymous and invalid paths before forwarding', async () => {
  assert.equal((await output.forwardEmailAdmin(request('{}', 'https://evil.example'), 'emails/preview', true)).status, 403);
  session = { userId: null };
  assert.equal((await output.forwardEmailAdmin(request('{}'), 'emails/preview', true)).status, 401);
  session = { userId: 'owner', getToken: async () => 'verified-admin-token' };
  for (const path of ['emails/../../users', 'emails/bad/send', 'emails/' + id + '/delete', 'settings']) {
    assert.equal((await output.forwardEmailAdmin(request('{}'), path, true)).status, 404);
  }
});

test('preview bounds the body and rejects unexpected fields, bad types and unsafe batch sizes', async () => {
  const oldBackend = process.env.BACKEND_URL;
  process.env.BACKEND_URL = 'https://backend.example';
  try {
    for (const body of ['{}', '{"kind":"launch","limit":"25"}', '{"kind":"launch","limit":101}', '{"kind":"custom","limit":1}', '{"kind":"launch","limit":1,"from":"evil@example.com"}', '{"kind":"launch","limit":1.5}']) {
      assert.equal((await output.forwardEmailAdmin(request(body), 'emails/preview', true)).status, 422);
    }
    assert.equal((await output.forwardEmailAdmin(request('x'.repeat(8193)), 'emails/preview', true)).status, 413);
    assert.equal((await output.forwardEmailAdmin(request('{"confirm":false}'), `emails/${id}/send`, true)).status, 422);
  } finally { if (oldBackend === undefined) delete process.env.BACKEND_URL; else process.env.BACKEND_URL = oldBackend; }
});

test('email proxy forwards only the Clerk token, safe origin and fixed event payload while preserving backend denial', async () => {
  const oldFetch = global.fetch, oldBackend = process.env.BACKEND_URL;
  process.env.BACKEND_URL = 'https://backend.example';
  global.fetch = async (url, options) => {
    assert.equal(String(url), 'https://backend.example/api/admin/launch/emails/preview');
    assert.equal(options.headers.authorization, 'Bearer verified-admin-token');
    assert.equal(options.headers.origin, 'https://www.zappa.in');
    assert.equal(options.cache, 'no-store');
    assert.equal(options.redirect, 'error');
    assert.deepEqual(JSON.parse(options.body), { kind: 'early_access', limit: 5 });
    return Response.json({ detail: 'Administrator access required' }, { status: 403 });
  };
  try {
    const response = await output.forwardEmailAdmin(request('{"kind":"early_access","limit":5}'), 'emails/preview', true);
    assert.equal(response.status, 403);
    assert.match(response.headers.get('cache-control'), /no-store/);
  } finally { global.fetch = oldFetch; if (oldBackend === undefined) delete process.env.BACKEND_URL; else process.env.BACKEND_URL = oldBackend; }
});

test('confirmed sends use the exact validated campaign ID and the backend rechecks authorization', async () => {
  const oldFetch = global.fetch, oldBackend = process.env.BACKEND_URL;
  process.env.BACKEND_URL = 'https://backend.example';
  global.fetch = async (url, options) => {
    assert.equal(String(url), `https://backend.example/api/admin/launch/emails/${id}/send`);
    assert.deepEqual(JSON.parse(options.body), { confirm: true });
    return Response.json({ id, queued: 3, status: 'queued' });
  };
  try { assert.equal((await output.forwardEmailAdmin(request('{"confirm":true}'), `emails/${id}/send`, true)).status, 200); }
  finally { global.fetch = oldFetch; if (oldBackend === undefined) delete process.env.BACKEND_URL; else process.env.BACKEND_URL = oldBackend; }
});
