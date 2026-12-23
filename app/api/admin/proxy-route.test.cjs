const assert = require('node:assert/strict');
const { test } = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const ts = require('typescript');
const source = ts.transpileModule(fs.readFileSync(path.join(__dirname, '[[...path]]', 'route.ts'), 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
let session;
const handlers = {};
new Function('require', 'exports', source)(name => { if (name === '@clerk/nextjs/server') return { auth: async () => session }; throw new Error('Unexpected dependency ' + name); }, handlers);
const request = query => ({ nextUrl: new URL('https://www.zappa.in/api/admin/users?' + (query || '')), headers: new Headers({ authorization: 'Bearer forged-browser-value', 'x-zappa-api-key': 'project-key' }) });
const context = segments => ({ params: Promise.resolve({ path: segments }) });

test('anonymous and missing Clerk tokens are denied before forwarding', async () => {
  for (const current of [{ userId: null }, { userId: 'regular', getToken: async () => null }]) {
    session = current;
    const response = await handlers.GET(request(), context(['users']));
    assert.equal(response.status, 401);
    assert.match(response.headers.get('cache-control'), /no-store/);
  }
});

test('signed-in non-admin denial from backend remains 403, including CSV', async () => {
  const previousFetch = global.fetch, previousBackend = process.env.BACKEND_URL;
  process.env.BACKEND_URL = 'https://worker.example';
  session = { userId: 'regular', getToken: async () => 'verified-clerk-token' };
  global.fetch = async (url, options) => {
    assert.equal(options.headers.authorization, 'Bearer verified-clerk-token');
    assert.equal(options.headers['x-zappa-api-key'], undefined);
    assert.equal(options.cache, 'no-store');
    assert.equal(options.redirect, 'error');
    return Response.json({ detail: 'Administrator access required' }, { status: 403 });
  };
  try {
    for (const segments of [['access'], ['overview'], ['users'], ['users', 'export.csv'], ['users', 'user_1'], ['projects'], ['system']]) {
      const response = await handlers.GET(request(), context(segments));
      assert.equal(response.status, 403);
      assert.equal(response.headers.get('cache-control'), 'private, no-store');
      assert.deepEqual(await response.json(), { detail: 'Administrator access required' });
    }
  } finally { global.fetch = previousFetch; if (previousBackend === undefined) delete process.env.BACKEND_URL; else process.env.BACKEND_URL = previousBackend; }
});

test('CSV forwarding preserves filters and download headers without browser credentials', async () => {
  const previousFetch = global.fetch, previousBackend = process.env.BACKEND_URL;
  process.env.BACKEND_URL = 'https://worker.example';
  session = { userId: 'admin', getToken: async () => 'verified-admin-session' };
  global.fetch = async (url, options) => {
    assert.equal(url.pathname, '/api/admin/users/export.csv');
    assert.equal(url.searchParams.get('q'), 'Aman');
    assert.equal(url.searchParams.get('sort'), 'project_count');
    assert.equal(Object.keys(options.headers).includes('cookie'), false);
    return new Response('name,email\n', { headers: { 'content-type': 'text/csv', 'content-disposition': 'attachment; filename="zappa-users.csv"' } });
  };
  try { const response = await handlers.GET(request('q=Aman&sort=project_count'), context(['users', 'export.csv'])); assert.equal(response.status, 200); assert.match(response.headers.get('content-disposition'), /attachment/); assert.equal(response.headers.get('referrer-policy'), 'no-referrer'); }
  finally { global.fetch = previousFetch; if (previousBackend === undefined) delete process.env.BACKEND_URL; else process.env.BACKEND_URL = previousBackend; }
});

test('path traversal and deeper routes cannot escape admin namespace', async () => {
  session = { userId: 'admin', getToken: async () => 'token' };
  for (const segments of [[], ['..'], ['users', '../events'], ['users', 'a/b'], ['users', 'id', 'events']]) assert.equal((await handlers.GET(request(), context(segments))).status, 400);
});

test('transport failure is a private 502 and no write methods are exposed', async () => {
  const previousFetch = global.fetch;
  session = { userId: 'admin', getToken: async () => 'token' };
  global.fetch = async () => { throw new Error('network'); };
  try { const response = await handlers.GET(request(), context(['overview'])); assert.equal(response.status, 502); assert.match(response.headers.get('cache-control'), /no-store/); }
  finally { global.fetch = previousFetch; }
  for (const method of ['POST', 'PATCH', 'PUT', 'DELETE']) assert.equal(handlers[method], undefined);
});
