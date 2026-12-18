# Shareable insights

Open **Share insights** in the project report toolbar, or visit `/share?projectId=YOUR_PROJECT_ID`.
The public `/share` page also provides a clearly labeled sample preview without signing in.

Choose an insights card or compact badge, light/dark appearance, and a rolling 7, 30, or 90 day UTC period. Create a live share link, then copy the iframe or direct link. **Add with AI** provides a previewable, copyable prompt for a website builder or coding assistant, including the current embed, responsive placement instructions, and React attribute guidance. The iframe is responsive up to the chosen width. The chart supports hover details, legend toggles, and a keyboard-accessible daily data table. Opening the data table may require scrolling within the iframe.

## Independent public API

Choose **Public API · build your own** in the sharing page to copy the project's public JSON URL, JavaScript example, or an AI prompt for building a custom interface. For example, the owner of `amansagar.in` can publish its visitor and view totals and use them on their own website without embedding Zappa's card.

```js
const response = await fetch('https://YOUR_ZAPPA_HOST/api/public/insights?token=YOUR_PUBLIC_SHARE_TOKEN&days=7', {
  credentials: 'omit',
  cache: 'no-store',
});
if (!response.ok) throw new Error(`Analytics unavailable (${response.status})`);
const { metrics, previous, series } = await response.json();
```

The response contains `metrics` and `previous`, each with numeric `visitors` and `pageviews`, and `series`, an array of `{date, visitors, pageviews}` daily UTC points. `metrics.visitors` counts distinct visitors across the whole period; do not sum daily visitor counts to calculate it. `previous` covers the preceding equally sized period. Supported `days` values are `7`, `30`, and `90` (default `7`).

This read-only endpoint supports anonymous cross-origin browser GET requests (`Access-Control-Allow-Origin: *`) and OPTIONS. No login cookies, private API keys, or tracker write keys are required. The share token is intentionally public and authorizes only that project's aggregate analytics, for any supported period. A request cannot select a different project by supplying a project ID or domain. Render the returned JSON with your own UI and refetch every 30 seconds while visible for live updates. Handle non-2xx responses, especially an expired/unavailable link (404) and rate limits (429, `Retry-After`). The backend allows 120 public requests per project per minute.

## Configuration

Set `SHARE_CARD_SECRET` on the Python backend to a cryptographically random secret of at least 32 characters. The existing `BACKEND_URL` must point to that backend. No database migration is needed.

Only an authenticated project owner can create a link, and doing so explicitly publishes aggregate visitors and page views. Anyone holding it can read those metrics for the supported periods. The endpoint does not return events, visitor identifiers, URLs, revenue, or project credentials.

Links expire after 30 days. Generate a new link and replace the embed to renew. Individual link revocation is not implemented; rotating `SHARE_CARD_SECRET` invalidates all links. Deleting the project or changing its owner also invalidates access.

Cards fetch immediately and refresh every 30 seconds while visible, with an immediate refresh when returning to the tab. This is polling, not event streaming. Failed updates display a warning; any last successful data is labeled accordingly. Demo embeds always remain labeled sample data and do not simulate live traffic.

Your hosting layer must allow framing `/embed/insights` on the intended destination websites. Do not add `X-Frame-Options: SAMEORIGIN` or a restrictive `frame-ancestors` policy to that public route. Restrict other authenticated pages as appropriate for your deployment.
