import test from 'node:test';
import assert from 'node:assert/strict';
import { mock } from 'node:test';
import worker from './index.mjs';

test('native origin fetch keeps its valid receiver', async () => {
  const native = mock.method(globalThis, 'fetch', function () {
    assert.ok(this === undefined || this === globalThis);
    return Promise.resolve(new Response('origin'));
  });
  try {
    const result = await worker.fetch(new Request('https://amansagar.in/'), {}, { waitUntil() {} });
    assert.equal(await result.text(), 'origin');
  } finally { native.mock.restore(); }
});

for (const status of [200, 307, 404, 500, 503]) {
  test(`records actual ${status}, preserves response and strips query`, async () => {
    const tasks = [], sent = [];
    const response = new Response('origin response', { status, headers: { 'x-origin': 'preserved' } });
    const env = { ZAPPA_PROJECT_ID: 'project', CRAWLER_API_KEY: 'test-only',
      ORIGIN: { fetch: async (req, options) => { assert.equal(options.redirect, 'manual'); assert.equal(req.headers.get('authorization'), null); return response; } },
      ZAPPA_API: { fetch: async (url, options) => { sent.push(JSON.parse(options.body)); return new Response('{"accepted":1}'); } },
    };
    const result = await worker.fetch(new Request('https://www.amansagar.in/docs?private=hidden', { headers: { 'user-agent': 'ChatGPT-User/1.0' } }), env, { waitUntil: p => tasks.push(p) });
    assert.equal(result, response);
    assert.equal(result.headers.get('x-origin'), 'preserved');
    await Promise.all(tasks);
    assert.equal(sent.length, 1);
    assert.equal(sent[0].requests[0].statusCode, status);
    assert.equal(sent[0].requests[0].path, '/docs');
    assert.equal(JSON.stringify(sent).includes('private'), false);
  });
}
test('ordinary visitors and static files do not emit observations', async () => {
  for (const [path, ua] of [['/', 'Mozilla/5.0'], ['/file.css', 'GPTBot/1.0']]) {
    const tasks = [];
    await worker.fetch(new Request('https://amansagar.in' + path, { headers: { 'user-agent': ua } }), { CRAWLER_API_KEY: 'test', ORIGIN: { fetch: async () => new Response('ok') } }, { waitUntil: p => tasks.push(p) });
    assert.equal(tasks.length, 0);
  }
});
test('delivery failure does not alter the website response', async () => {
  const tasks = [];
  const response = await worker.fetch(new Request('https://amansagar.in/', { headers: { 'user-agent': 'GPTBot/1.0' } }), { CRAWLER_API_KEY: 'test', ORIGIN: { fetch: async () => new Response('site', { status: 200 }) }, ZAPPA_API: { fetch: async () => { throw Error('offline'); } } }, { waitUntil: p => tasks.push(p) });
  await Promise.all(tasks);
  assert.equal(await response.text(), 'site');
});
