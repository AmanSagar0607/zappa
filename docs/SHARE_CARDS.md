# Project public analytics

Open a project's **⋯ → Share insights**, or `/dashboard/projects/PROJECT_ID/sharing`. All settings live in the authenticated project workspace. Older `/share?projectId=...` links redirect there; `/share` redirects to the project list.

Projects are private by default. Choose **Public**, select permissions, and **Save changes**. The saved public API URL is then available along with JavaScript, iframe code, and a website-builder AI prompt. Settings persist across visits.

## Permissions

| Permission | Public response |
| --- | --- |
| `visitors` | `metrics.visitors`, distinct visitors across the selected period |
| `pageviews` | `metrics.pageviews`, total page views across the selected period |
| `realtime` | `realtime.active_visitors`, distinct visitors seen in the last five minutes, plus `window_seconds: 300` |
| `history` | `series`, daily UTC counts for selected visitors/pageviews metrics |
| `comparison` | `previous`, preceding equally sized period totals for selected visitors/pageviews metrics |

At least one of visitors, page views, or active visitors is required to publish. Trends and comparisons require a selected period metric. Unselected fields are omitted, not returned as zero. Visitor identities, individual events, URLs, revenue, and private API keys are never exposed. Each response also includes `permissions`, `days`, `timezone`, `generated_at`, and `refresh_interval_seconds: 15`.

## Immediate revocation

**Make private now**, or save with **Private** selected, blocks subsequent public reads immediately. Every request checks the current persisted visibility, owner, link ID, and permissions. Removing a permission affects existing API URLs on their next request. Unsaved changes do not affect the public API.

Publishing again generates a new URL; old revoked URLs stay invalid. URLs otherwise remain stable and have no automatic expiry. Deleting the project, deleting the owner's profile, transferring ownership, or rotating `SHARE_CARD_SECRET` also blocks existing links. Legacy 30-day links are no longer accepted: the owner must explicitly publish in project settings.

Already disclosed data cannot be recalled from third-party clients. The provided card polls every 15 seconds while visible, refreshes immediately when the tab becomes visible, and clears previously displayed data when the API returns 403/404. Custom consumers must do the same. The API returns fresh database values with `Cache-Control: no-store`; this is polling, not event streaming.

## Independent public API

```js
const response = await fetch('https://YOUR_ZAPPA_HOST/api/public/insights?token=PUBLIC_TOKEN&days=7', {
  credentials: 'omit',
  cache: 'no-store',
});
if (!response.ok) throw new Error(`Unavailable or private (${response.status})`);
const analytics = await response.json();
// Render only fields actually present. Never replace missing permissions with zero.
```

The endpoint supports anonymous cross-origin GET/OPTIONS with `Access-Control-Allow-Origin: *`. No login cookies, tracker keys, or private API keys are needed. The public token identifies exactly one published project and its current permissions. Supplying another domain or project ID cannot change its scope. Supported `days` values: `7`, `30`, `90` (default `7`). Do not sum daily visitors to calculate whole-period unique visitors.

Handle 404 (private/revoked link), 429 (`Retry-After`), and other errors. Public requests are limited to 240 per project per minute. Refresh at the response's suggested interval while visible, and stop timers on unmount.

## Deployment

Apply Alembic migration `0015_public_sharing` before serving this version. Set a cryptographically random backend `SHARE_CARD_SECRET` with at least 32 characters, and configure the frontend's existing `BACKEND_URL`. For the existing Render service, `RUN_DB_MIGRATIONS_ON_STARTUP=true` runs Alembic before accepting traffic, serialized with a PostgreSQL advisory lock. Other installations can run `alembic upgrade head` explicitly.

Allow framing `/embed/insights` on destination websites; do not apply `X-Frame-Options: SAMEORIGIN` or restrictive `frame-ancestors` policies to that public route. Owner settings remain authenticated.

## Shared card chart

The sharing preview and `/embed/insights` both use the same Liveline chart. It draws real daily UTC visitor buckets, or page views when only that metric is published. Period totals continue to come directly from `metrics`; daily visitor counts are never summed into a period total. Hover or drag to inspect a day, or focus the chart and use arrow keys, Home, End, and Escape. System/light/dark modes and reduced-motion preferences apply to the canvas as well as the card.

The chart spans the selected 7, 30, or 90 days. Its endpoint represents the current UTC day's count, updated by the existing polling. Missing dates/permissions are never filled with invented zeros, and old history is never extended into a new observation. Incomplete, single-day, or old snapshots receive a text state instead of an invented continuous line. The compact badge deliberately omits the chart. Websites that build their own graph from the public API must update their own renderer; iframe embeds automatically use this shared component.

Chart adapter check: `node --test app/share/traffic-chart-data.test.cjs`. For local visual checks only, run `node scripts/liveline-mock-api.cjs`, start Next with `BACKEND_URL=http://127.0.0.1:8124`, and open `/embed/insights?token=visitors&days=30&theme=light`. Tokens `pageviews`, `zero`, `single`, `gaps`, `past`, `no-history`, `revoked`, and `error` select clearly labeled fixtures. The fixture is a separate local server and never writes production analytics.

Unit checks: `python -m unittest test_public_sharing test_api_keys -v` from `backend`. These use isolated in-memory unit databases and never read or mutate the production database.
