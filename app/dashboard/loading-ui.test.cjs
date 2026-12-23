const assert = require('node:assert/strict');
const { test } = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const Module = require('node:module');
const ts = require('typescript');
const React = require('react');
const { renderToStaticMarkup } = require('react-dom/server');
const root = path.resolve(__dirname, '../..');

require.extensions['.tsx'] = (module, file) => module._compile(ts.transpileModule(fs.readFileSync(file, 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2022, esModuleInterop: true } }).outputText, file);
require.extensions['.css'] = module => { module.exports = { __esModule: true, default: new Proxy({}, { get: (_, name) => String(name) }) }; };
const originalLoad = Module._load;
let auth = { userId: 'user-a', orgId: 'org-a', sessionId: 'session-a' };
Module._load = function (request, parent, main) {
  if (request === '@clerk/nextjs') return { useAuth: () => auth };
  if (request.startsWith('@/')) request = path.join(root, request.slice(2));
  return originalLoad.call(this, request, parent, main);
};
const { ProjectCardSkeleton, ChartSkeleton, TableSkeleton, DashboardSkeleton, ReportSkeleton } = require('./loading-ui.tsx');
const AuthDataCache = require('../auth-data-cache.tsx').default;
const element = React.createElement;

test('website loading shares the actual card, chart, and footer geometry', () => {
  const html = renderToStaticMarkup(element(ProjectCardSkeleton));
  for (const name of ['card', 'cardHead', 'projectArea', 'chartTotal', 'cardFoot']) assert.match(html, new RegExp(`class="[^"]*\\b${name}\\b`));
  assert.match(html, /role="status"/);
  assert.match(html, /aria-busy="true"/);
  assert.match(html, /inert=""/);
  assert.doesNotMatch(html, /spinner|[0-9]+ visitors/);
});

test('table loading preserves ReUI headers, row heights, and column counts', () => {
  const html = renderToStaticMarkup(element(TableSkeleton, { columns: 8, rows: 5 }));
  assert.equal((html.match(/data-slot="table-head"/g) || []).length, 8);
  assert.equal((html.match(/data-slot="table-cell"/g) || []).length, 40);
  assert.match(html, /data-pattern="c-table-10"/);
});

test('dashboard and chart loading reuse responsive content classes with one reduced-motion rule', () => {
  const html = renderToStaticMarkup(element(DashboardSkeleton));
  assert.match(html, /class="kpis"/);
  assert.equal((html.match(/class="kpi statCard"/g) || []).length, 3);
  assert.match(html, /overviewAudience/);
  assert.match(renderToStaticMarkup(element(ChartSkeleton)), /class="plot chartPlot"/);
  const css = fs.readFileSync(path.join(__dirname, 'loading-ui.module.css'), 'utf8');
  assert.match(css, /prefers-reduced-motion:reduce/);
  assert.match(css, /\.loading \.loading,\.loading \[data-slot=skeleton\]\{animation:none\}/);
});

test('data caches reset for user, organization, and session changes', () => {
  const first = AuthDataCache({ children: null });
  for (const field of ['userId', 'orgId', 'sessionId']) {
    const before = auth; auth = { ...auth, [field]: 'different' };
    assert.notEqual(AuthDataCache({ children: null }).key, first.key);
    auth = before;
  }
  const cacheA = first.props.value.provider(), cacheB = first.props.value.provider();
  cacheA.set('/api/projects', { data: ['private'] });
  assert.equal(cacheB.has('/api/projects'), false);
});

test('dashboard navigation uses client transitions and a persistent layout shell', () => {
  const home = fs.readFileSync(path.join(__dirname, 'HomeDashboard.tsx'), 'utf8');
  const developer = fs.readFileSync(path.join(__dirname, 'developers/DeveloperApis.tsx'), 'utf8');
  assert.doesNotMatch(home + developer, /window\.location\.(assign|replace|reload)\(/);
  assert.doesNotMatch(home, /key=\{`\$\{sidebarProject.id\}:\$\{routeSection\}`\}/);
  assert.match(fs.readFileSync(path.join(__dirname, 'layout.tsx'), 'utf8'), /<DashboardWorkspace/);
  assert.match(fs.readFileSync(path.join(__dirname, 'useOverviewReport.ts'), 'utf8'), /useSWR\(key, fetchReport,/);
});

test('sidebar and navbar use the same theme-aware chrome background', () => {
  const postcss = require('postcss');
  const css = postcss.parse(fs.readFileSync(path.join(__dirname, 'home-dashboard.module.css'), 'utf8'));
  const backgrounds = new Map();
  css.walkRules(rule => {
    if (!['.sidebar', '.topbar'].includes(rule.selector)) return;
    rule.walkDecls('background', declaration => backgrounds.set(rule.selector, declaration.value));
  });
  assert.equal(backgrounds.get('.sidebar'), 'var(--app-chrome-background)');
  assert.equal(backgrounds.get('.topbar'), backgrounds.get('.sidebar'));
});


test('project report loading matches graphs, tables, settings and live content', () => {
  const overview = renderToStaticMarkup(element(ReportSkeleton, { section: 'overview' }));
  assert.match(overview, /Loading dashboard/);
  assert.match(overview, /<svg/);
  for (const section of ['pages', 'campaigns', 'events', 'api-keys', 'logs', 'domains']) {
    const html = renderToStaticMarkup(element(ReportSkeleton, { section }));
    assert.match(html, /data-slot="table"/);
    assert.doesNotMatch(html, /Loading website|cardHead|projectArea/);
  }
  for (const section of ['settings', 'installation', 'apis', 'integrations', 'create']) {
    const html = renderToStaticMarkup(element(ReportSkeleton, { section }));
    assert.match(html, /Loading settings/);
    assert.doesNotMatch(html, /data-slot="table"|Loading website/);
  }
  assert.match(renderToStaticMarkup(element(ReportSkeleton, { section: 'live' })), /Loading live activity/);
  const funnel = renderToStaticMarkup(element(ReportSkeleton, { section: 'funnels' }));
  assert.match(funnel, /Loading funnel/);
  assert.doesNotMatch(funnel, /data-slot="table"/);
  assert.doesNotMatch(renderToStaticMarkup(element(ReportSkeleton, { section: 'pending' })), /Loading website|data-slot="table"/);
});

test('graph placeholders have a chart silhouette instead of a solid plot block', () => {
  const html = renderToStaticMarkup(element(ChartSkeleton));
  assert.match(html, /<svg[^>]+aria-hidden="true"/);
  assert.match(html, /class="chartLine"/);
  assert.doesNotMatch(html, /chartInk/);
});
