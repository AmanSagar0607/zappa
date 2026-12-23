import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';

const origin = 'https://zappa.test';
const project = { id: 'one', name: 'Original', verified: false };
const server = setupServer(
  http.post(origin + '/api/projects', () => HttpResponse.json({ id: 'two', name: 'New', write_key: 'fixture-secret' })),
  http.patch(origin + '/api/projects/one/name', () => HttpResponse.json({ name: 'Renamed' })),
  http.delete(origin + '/api/projects/one', () => new HttpResponse(null, { status: 204 })),
  http.post(origin + '/api/projects/one/verification/check', () => HttpResponse.json({ verified: true })),
);
before(() => server.listen({ onUnhandledRequest: 'error' }));
after(() => server.close());

for (const [action, method, path, id, expected] of [
  ['create', 'POST', '/api/projects', 'two', [project, { id: 'two', name: 'New' }]],
  ['rename', 'PATCH', '/api/projects/one/name', 'one', [{ ...project, name: 'Renamed' }]],
  ['delete', 'DELETE', '/api/projects/one', 'one', []],
  ['verify', 'POST', '/api/projects/one/verification/check', 'one', [{ ...project, verified: true }]],
]) {
  test(action + ' updates the project list without waiting for a GET', async () => {
    const { updateProjectCache } = await import('./project-cache.ts');
    const response = await fetch(origin + path, { method });
    assert.ok(response.ok);
    const payload = response.status === 204 ? {} : await response.json();
    const cache = new Map([
      ['/api/projects', [project]],
      ['/api/projects/' + id + '/overview?start=2026-01-01', { stale: true }],
      ['/api/projects/other/overview', { untouched: true }],
    ]);
    const mutate = async (key, data, options) => {
      assert.equal(options.revalidate, false);
      for (const entry of cache.keys()) {
        if (typeof key === 'function' ? key(entry) : key === entry) {
          cache.set(entry, typeof data === 'function' ? data(cache.get(entry)) : data);
        }
      }
    };
    await updateProjectCache(mutate, action, id, payload);
    assert.deepEqual(cache.get('/api/projects'), expected);
    assert.equal(cache.get('/api/projects/' + id + '/overview?start=2026-01-01'), undefined);
    assert.deepEqual(cache.get('/api/projects/other/overview'), { untouched: true });
  });
}
