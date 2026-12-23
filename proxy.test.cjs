const assert = require('node:assert/strict');
const { test } = require('node:test');
const fs = require('node:fs');
const ts = require('typescript');
const source = ts.transpileModule(fs.readFileSync(require('node:path').join(__dirname, 'proxy.ts'), 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;

function load(configured) {
  const output = {}; let protectCount = 0;
  const nextResponse = { next: () => ({ kind: 'next' }), json: (body, options) => ({ body, status: options.status }), redirect: url => ({ kind: 'redirect', url: String(url) }) };
  new Function('require', 'exports', source)(name => name === '@clerk/nextjs/server' ? { clerkMiddleware: callback => async request => { await callback({ protect: async () => { protectCount++; } }, request); return nextResponse.next(); } } : name === 'next/server' ? { NextResponse: nextResponse } : name === './lib/clerk-config' ? { clerkConfigured: configured } : (() => { throw new Error(name); })(), output);
  return { ...output, count: () => protectCount };
}
const request = pathname => ({ nextUrl: { pathname, clone: () => new URL('https://www.zappa.in' + pathname) } });

test('admin pages receive Clerk protection and are included in matcher', async () => {
  const proxy = load(true);
  for (const pathname of ['/admin', '/admin/users', '/admin/users/user_1', '/admin/projects', '/admin/system']) await proxy.default(request(pathname));
  assert.equal(proxy.count(), 5);
  assert.ok(proxy.config.matcher.includes('/admin(.*)'));
});

test('admin APIs use route authorization so their explicit 401/403 responses survive middleware', async () => {
  const proxy = load(true);
  await proxy.default(request('/api/admin/users/export.csv'));
  assert.equal(proxy.count(), 0);
  await proxy.default(request('/api/projects'));
  assert.equal(proxy.count(), 1);
});

test('unconfigured auth never allows admin APIs or pages through', async () => {
  const proxy = load(false);
  assert.equal(proxy.default(request('/api/admin/overview')).status, 503);
  assert.equal(proxy.default(request('/admin/users')).kind, 'redirect');
  assert.equal(proxy.default(request('/api/public/insights')).kind, 'next');
});
