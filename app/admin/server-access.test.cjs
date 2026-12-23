const assert = require('node:assert/strict');
const { test } = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const ts = require('typescript');
const source = ts.transpileModule(fs.readFileSync(path.join(__dirname, 'server-access.ts'), 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;

function load(configured, session) {
  const out = {};
  new Function('require', 'exports', source)(name => name === '@clerk/nextjs/server' ? { auth: async () => session } : name === '@/lib/clerk-config' ? { clerkConfigured: configured } : (() => { throw new Error(name); })(), out);
  return out.getAdminAccess;
}

test('server layout gate fails closed before private rendering', async () => {
  assert.equal((await load(false, null)()).status, 503);
  assert.equal((await load(true, { userId: null })()).status, 401);
  const previousFetch = global.fetch;
  try {
    global.fetch = async () => Response.json({ detail: 'Not admin' }, { status: 403 });
    assert.equal((await load(true, { userId: 'regular', getToken: async () => 'session' })()).status, 403);
    global.fetch = async () => Response.json({ is_admin: true, id: 'different-user' });
    assert.equal((await load(true, { userId: 'regular', getToken: async () => 'session' })()).status, 403);
  } finally { global.fetch = previousFetch; }
});

test('server gate accepts only matching backend authorization and never caches it', async () => {
  const previousFetch = global.fetch, previousBackend = process.env.BACKEND_URL;
  process.env.BACKEND_URL = 'https://worker.example';
  global.fetch = async (url, options) => {
    assert.equal(url.pathname, '/api/admin/access');
    assert.equal(options.headers.authorization, 'Bearer clerk-session');
    assert.equal(options.cache, 'no-store');
    assert.equal(options.redirect, 'error');
    return Response.json({ id: 'owner', is_admin: true });
  };
  try { assert.deepEqual(await load(true, { userId: 'owner', getToken: async () => 'clerk-session' })(), { status: 200, id: 'owner' }); }
  finally { global.fetch = previousFetch; if (previousBackend === undefined) delete process.env.BACKEND_URL; else process.env.BACKEND_URL = previousBackend; }
});
