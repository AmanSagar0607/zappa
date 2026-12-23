const assert = require('node:assert/strict');
const { test } = require('node:test');
const fs = require('node:fs');
const Module = require('node:module');
const path = require('node:path');
const ts = require('typescript');
const file = path.join(__dirname, 'traffic-chart-data.ts');
const compiled = ts.transpileModule(fs.readFileSync(file, 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const mod = new Module(file, module); mod.filename = file; mod.paths = module.paths; mod._compile(compiled, file);
const { DAY_SECONDS, trafficChartData, trafficWindowSeconds, nearestTrafficPoint } = mod.exports;
const now = Date.parse('2026-12-23T12:00:00Z') / 1000;
const observed = (date, visitors, pageviews) => ({ date, visitors, pageviews });

test('daily buckets use UTC seconds, preserve zero, and sort observed counts without filling', () => {
  const result = trafficChartData([observed('2026-12-23', 0), observed('2026-12-21', 8), observed('2026-12-22', 3)], 'visitors', 30, now);
  assert.deepEqual(result.data.map(p => p.value), [8, 3, 0]);
  assert.equal(result.data[1].time - result.data[0].time, DAY_SECONDS);
  assert.equal(result.data[2].time, Date.parse('2026-12-23T00:00:00Z') / 1000);
  assert.equal(result.canPlot, true);
});
test('pageview-only permissions never become zero visitors', () => {
  const points = [observed('2026-12-22', undefined, 40), observed('2026-12-23', undefined, 18)];
  assert.deepEqual(trafficChartData(points, 'visitors', 30, now).data, []);
  assert.deepEqual(trafficChartData(points, 'pageviews', 30, now).data.map(p => p.value), [40, 18]);
});
test('invalid, nonfinite, negative, future, and missing counts are not observations', () => {
  const points = [observed('2026-02-30', 7), observed('invalid', 9), observed('2026-12-20', Infinity), observed('2026-12-21', -1), observed('2026-12-22', NaN), observed('2026-12-23', undefined), observed('2026-12-24', 3)];
  assert.deepEqual(trafficChartData(points, 'visitors', 30, now).data, []);
});
test('missing dates or values cannot be bridged by a continuous chart', () => {
  const result = trafficChartData([observed('2026-12-20', 1), observed('2026-12-21', undefined), observed('2026-12-22', 3), observed('2026-12-23', 5)], 'visitors', 30, now);
  assert.equal(result.gaps, true); assert.equal(result.canPlot, false);
  assert.deepEqual(result.data.map(p => p.value), [1, 3, 5]);
});
test('single observations and old snapshots are not extended into fake live history', () => {
  assert.equal(trafficChartData([observed('2026-12-23', 5)], 'visitors', 30, now).canPlot, false);
  const old = trafficChartData([observed('2026-12-21', 3), observed('2026-12-22', 5)], 'visitors', 30, now);
  assert.equal(old.current, false); assert.equal(old.canPlot, false);
});
test('selected 7/30/90 day ranges include exactly their observed UTC buckets', () => {
  const today = Math.floor(now / DAY_SECONDS) * DAY_SECONDS;
  const points = Array.from({ length: 100 }, (_, i) => observed(new Date((today - (99 - i) * DAY_SECONDS) * 1000).toISOString().slice(0, 10), i));
  for (const days of [7, 30, 90]) {
    const result = trafficChartData(points, 'visitors', days, now);
    assert.equal(result.data.length, days); assert.equal(result.canPlot, true);
  }
});
test('scrubbing resolves to a real bucket instead of displaying interpolated visitors', () => {
  const data = trafficChartData([observed('2026-12-22', 2), observed('2026-12-23', 9)], 'visitors', 30, now).data;
  assert.equal(nearestTrafficPoint(data, data[0].time + DAY_SECONDS * .2), 0);
  assert.equal(nearestTrafficPoint(data, data[0].time + DAY_SECONDS * .8), 1);
  assert.equal(nearestTrafficPoint([], now), -1);
});
test('Liveline display padding never clips the first day near UTC midnight', () => {
  const lateNow = Date.parse('2026-12-23T23:59:59Z') / 1000;
  const today = Math.floor(lateNow / DAY_SECONDS) * DAY_SECONDS;
  for (const days of [7, 30, 90]) {
    const window = trafficWindowSeconds(days);
    const leftEdge = lateNow + window * .015 - window;
    assert.ok(leftEdge < today - (days - 1) * DAY_SECONDS);
  }
});
