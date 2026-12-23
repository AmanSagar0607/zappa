const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const vm = require('node:vm');
const ts = require('typescript');
const { NextRequest, NextResponse } = require('next/server');
const { unstable_doesMiddlewareMatch } = require('next/experimental/testing/server');
const compiled = ts.transpileModule(fs.readFileSync('proxy.ts', 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
}).outputText;
const key = 'ZappaCrawler_' + 'x'.repeat(40);
async function setup({ env = { ZAPPA_PROJECT_ID: 'server-project', ZAPPA_CRAWLER_KEY: key }, auth = false, fail = false } = {}) {
  const { createNextCrawlerProxy } = await import('@aman-sagar06077/zappa-analytics/next-crawler');
  const sent = [], diagnostics = [], scheduled = [], authCalls = [], protectionCalls = [];
  const exports = {};
  const authResponse = NextResponse.next();
  vm.runInNewContext(compiled, {
    exports, process: { env }, console: { warn: (...args) => diagnostics.push(args) },
    require(name) {
      if (name === 'next/server') return { NextResponse };
      if (name === './lib/clerk-config') return { clerkConfigured: auth };
      if (name === '@clerk/nextjs/server') return { clerkMiddleware: callback => async (...args) => { authCalls.push(args); await callback({ protect: async () => protectionCalls.push(args[0].nextUrl.pathname) }, args[0]); return authResponse; } };
      if (name.endsWith('/next-crawler')) return { createNextCrawlerProxy: options => createNextCrawlerProxy({ ...options, fetchImpl: async (url, init) => { sent.push({ url: String(url), ...init }); if (fail) throw Error('offline'); return { ok: true, json: async () => ({ accepted: 1 }) }; } }) };
      throw Error('Unexpected import ' + name);
    },
  });
  const event = { waitUntil: promise => scheduled.push(promise) };
  const request = (path, ua = 'ChatGPT-User/1.0', method = 'GET') => new NextRequest('https://www.zappa.in' + path, { method, headers: { 'user-agent': ua } });
  return { ...exports, sent, diagnostics, scheduled, authCalls, protectionCalls, authResponse, event, request };
}
test('public crawler pages report stripped paths without changing the response', async () => {
  const s = await setup();
  const response = s.default(s.request('/pricing?private=hidden'), s.event);
  await Promise.all(s.scheduled);
  assert.equal(response.headers.get('x-middleware-next'), '1');
  assert.equal(s.sent.length, 1);
  const body = JSON.parse(s.sent[0].body);
  assert.equal(body.projectId, 'server-project');
  assert.equal(body.requests[0].path, '/pricing');
  assert.equal(body.requests[0].hostname, 'www.zappa.in');
  assert.equal(s.sent[0].headers['X-Zappa-Crawler-Key'], key);
});
test('ordinary users, private routes, API calls, and assets do not emit crawler events', async () => {
  const s = await setup();
  s.default(s.request('/', 'Mozilla/5.0 Chrome/154 Safari/537.36'), s.event);
  for (const path of ['/dashboard/home', '/account', '/admin', '/admin/users', '/api/events', '/api/ai-crawlers', '/_next/static/app.js', '/logo.svg']) s.default(s.request(path), s.event);
  assert.equal(s.sent.length, 0);
  assert.equal(s.scheduled.length, 0);
});
test('Clerk response and request/event forwarding are preserved', async () => {
  const s = await setup({ auth: true });
  const req = s.request('/docs');
  assert.equal(await s.default(req, s.event), s.authResponse);
  assert.equal(s.authCalls[0][0], req);
  assert.equal(s.authCalls[0][1], s.event);
  await Promise.all(s.scheduled);
  assert.equal(s.sent.length, 1);
});
test('project fallback, disabled configuration, and delivery failures remain safe', async () => {
  const s = await setup({ env: { NEXT_PUBLIC_ZAPPA_PROJECT_ID: 'fallback-project', ZAPPA_CRAWLER_KEY: key }, fail: true });
  s.default(s.request('/'), s.event);
  await Promise.all(s.scheduled);
  assert.equal(JSON.parse(s.sent[0].body).projectId, 'fallback-project');
  assert.ok(s.diagnostics.some(row => row.includes('collector_transport_error')));
  for (const env of [{}, { ZAPPA_PROJECT_ID: 'p', ZAPPA_CRAWLER_KEY: 'bad-key' }]) {
    const disabled = await setup({ env });
    assert.equal(disabled.default(disabled.request('/'), disabled.event).status, 200);
    assert.equal(disabled.sent.length, 0);
  }
});
test('matcher includes public pages and protected APIs but excludes static assets', async () => {
  const s = await setup();
  for (const path of ['/', '/pricing', '/docs/quickstart', '/waitlist', '/sign-in', '/dashboard/home', '/account', '/api/events', '/api/projects/p']) assert.equal(unstable_doesMiddlewareMatch({ config: s.config, url: path }), true, path);
  for (const path of ['/_next/static/app.js', '/_next/image', '/favicon.ico', '/originkit/cta-02/sample-pages.webp', '/robots.txt', '/sitemap.xml']) assert.equal(unstable_doesMiddlewareMatch({ config: s.config, url: path }), false, path);
});

test('admin pages are protected while admin APIs preserve route-level authorization', async () => {
  const s = await setup({ auth: true });
  for (const path of ['/admin', '/admin/users', '/admin/users/user_1', '/admin/projects', '/admin/system']) {
    await s.default(s.request(path), s.event);
    assert.equal(unstable_doesMiddlewareMatch({ config: s.config, url: path }), true);
  }
  assert.equal(s.protectionCalls.length, 5);
  await s.default(s.request('/api/admin/users/export.csv'), s.event);
  assert.equal(s.protectionCalls.length, 5);
  await s.default(s.request('/api/projects'), s.event);
  assert.equal(s.protectionCalls.length, 6);
  assert.equal(s.sent.length, 0);
});
test('unconfigured authentication denies admin pages and APIs', async () => {
  const s = await setup();
  assert.equal(s.default(s.request('/api/admin/overview'), s.event).status, 503);
  assert.equal(s.default(s.request('/admin/users'), s.event).status, 307);
  assert.equal(s.default(s.request('/api/public/insights'), s.event).headers.get('x-middleware-next'), '1');
});
