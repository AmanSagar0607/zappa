const assert = require('node:assert/strict');
const { test } = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const ts = require('typescript');
const source = ts.transpileModule(fs.readFileSync(path.join(__dirname, 'route.ts'), 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;
const handlers = {};
new Function('exports', source)(handlers);
const request = query => ({ nextUrl: new URL(`https://zappa.example/api/public/insights?${query}`) });

test('public API supports anonymous browser preflight without credentialed CORS', () => {
  const response = handlers.OPTIONS();
  assert.equal(response.status, 204);
  assert.equal(response.headers.get('access-control-allow-origin'), '*');
  assert.equal(response.headers.get('access-control-allow-methods'), 'GET, OPTIONS');
  assert.equal(response.headers.get('access-control-allow-credentials'), null);
});

test('invalid public requests fail with CORS-readable errors before reaching the backend', async () => {
  for (const query of ['', 'token=example&days=365', `token=${'x'.repeat(2049)}`]) {
    const response = await handlers.GET(request(query));
    assert.equal(response.status, 400);
    assert.equal(response.headers.get('access-control-allow-origin'), '*');
    assert.equal(response.headers.get('cache-control'), 'no-store');
  }
});

test('public proxy forwards only the scoped token and period, and preserves rate-limit feedback', async () => {
  const previousFetch = global.fetch;
  const previousBackend = process.env.BACKEND_URL;
  process.env.BACKEND_URL = 'https://backend.example';
  global.fetch = async (url, options) => {
    assert.equal(url.origin, 'https://backend.example');
    assert.equal(url.pathname, '/api/public/insights');
    assert.equal(url.searchParams.get('token'), 'public-token');
    assert.equal(url.searchParams.get('days'), '30');
    assert.equal(url.searchParams.has('projectId'), false);
    assert.equal(options.headers, undefined);
    assert.equal(options.cache, 'no-store');
    return new Response(JSON.stringify({ detail: 'Retry shortly' }), { status: 429, headers: { 'Retry-After': '60' } });
  };
  try {
    const response = await handlers.GET(request('token=public-token&days=30&projectId=another-project'));
    assert.equal(response.status, 429);
    assert.equal(response.headers.get('retry-after'), '60');
    assert.equal(response.headers.get('access-control-allow-origin'), '*');
    assert.equal(response.headers.get('access-control-expose-headers'), 'Retry-After');
    assert.deepEqual(await response.json(), { detail: 'Retry shortly' });
  } finally {
    global.fetch = previousFetch;
    if (previousBackend === undefined) delete process.env.BACKEND_URL;
    else process.env.BACKEND_URL = previousBackend;
  }
});

test('backend failures remain readable to an independent website', async () => {
  const previousFetch = global.fetch;
  const previousBackend = process.env.BACKEND_URL;
  process.env.BACKEND_URL = 'https://backend.example';
  global.fetch = async () => { throw new Error('offline'); };
  try {
    const response = await handlers.GET(request('token=public-token'));
    assert.equal(response.status, 502);
    assert.equal(response.headers.get('access-control-allow-origin'), '*');
  } finally {
    global.fetch = previousFetch;
    if (previousBackend === undefined) delete process.env.BACKEND_URL;
    else process.env.BACKEND_URL = previousBackend;
  }
});
