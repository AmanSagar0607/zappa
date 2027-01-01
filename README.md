# Zappa

Revenue and acquisition analytics for SaaS founders, indie hackers and developers. Zappa preserves the existing Next.js dashboard, FastAPI collector/reporting service, and compatible browser/NPM tracking SDKs.

**Continuing development? Read [DEVELOPER_HANDOFF.md](DEVELOPER_HANDOFF.md)** for the active production services, latest release, local setup, deployment procedure, verified checks and unresolved email/monitoring work. It contains no private credentials.

## Read-only platform administration

### Public launch settings

Owners can open `/admin/launch` to enable the public waitlist or reopen the normal site. The setting is persisted in PostgreSQL by migration `0017_launch_settings`; saving takes effect on subsequent uncached requests without redeployment. Waitlist mode initially defaults to enabled. Anonymous public and dashboard/signup requests redirect to `/waitlist`, while verified signed-in customers retain their dashboards. Sign-in and admin entry points remain available, with existing backend authorization still enforced. Tracking APIs and static assets remain available. If the launch-mode service is unavailable, the public gate fails open so a settings outage does not lock out the website.

The launch page also lists consented waitlist emails with pagination. Its GET/PATCH settings and submission-list endpoints enforce the exact backend admin allowlist; the frontend mutation proxy also checks same-origin requests and bounds/validates the request body. The public mode endpoint returns only a boolean and never email addresses. Analytics administration remains read-only; launch configuration is the explicit owner-write exception.

### Waitlist confirmation emails (Resend)

**Lifecycle email flows are now implemented.** See [EMAIL_FLOWS.md](EMAIL_FLOWS.md) for the current sender policy, admin preview/approval controls, real position tracking, unsubscribe links, support routing, migration 0019 and deployment configuration. This runbook supersedes older email setup snapshots in the handoff.

Apply Alembic migration `0018_waitlist_email` before deploying the backend. Set backend-only `RESEND_API_KEY` (a Resend sending key) and `RESEND_FROM_EMAIL` (for example `Zappa <hello@zappa.in>`, **only after verifying that domain in Resend**). On Cloudflare, add the API key as a Secret and the sender as a Text binding on the API Worker; on other hosts use server environment variables. Never use a `NEXT_PUBLIC_` variable. Keep Resend open/click tracking disabled for this transactional stream.

The owner-approved sender policy is `hello@zappa.in` for waitlist confirmations, early-access invitations and launch announcements; `notifications@zappa.in` for waitlist-position updates; and `support@zappa.in` for customer enquiries. Campaigns require an explicit admin preview and approval; launch sending additionally requires public access and the public mailing-address setting.

New consented signups are saved and queued atomically, then receive a branded HTML and plain-text confirmation: “You’re on the list! We’ll email you when early access opens.” Signup/deployment does not automatically send campaigns, add Resend contacts, or notify historical waitlist addresses. Repeat submissions do not queue duplicate confirmations. A provider outage never removes a signup or falsely reports that it was rejected.

The durable outbox uses an atomic claim and a stable Resend idempotency key. Temporary network/429/5xx failures retry (maximum five attempts within 23 hours of the first attempt); permanent provider errors remain failed for operator review. Conventional API hosting polls every minute; Cloudflare retries on its existing hourly maintenance trigger. Missing credentials leave entries pending without attempting delivery. `sent` means Resend accepted the message, not verified inbox delivery; this feature does not add delivery webhooks. Outbox fields record status, attempt count, sanitized failure category and Resend message ID, without logging recipient addresses or keys. No historical signups are automatically backfilled.

### Hyperdrive query budget

Homepage project cards request `summary?compact=true` and refresh once per minute while visible; they do not open a separate database-polling live stream per card. Compact summaries retain ownership checks and calendar/timezone rules, returning the totals and daily sparkline without the full report’s sessions, previous window and breakdowns. The main report remains available unchanged.

Live event streams poll every 10 seconds (previously two). Analytics refreshes triggered by these streams are limited to once per 30 seconds, and streams pause in hidden browser tabs. Live activity retains its durable cursor when reconnecting. Installation checks run every 30 seconds while visible. Ingestion is unchanged: these controls reduce dashboard reads, not accepted event volume. Hyperdrive caching is separate from avoiding queries; do not promise that these changes reset or eliminate an account’s daily quota. Deploy the frontend and backend together for all reductions to take effect.

The owner console lives at `/admin`, with Overview, Users, User detail, Projects, and System health. It reuses Zappa's dashboard header, navigation, tables, charts, fonts, and theme. There are no delete, suspend, impersonation, billing, or plan controls. Account identity is visible only to administrators; customer-site usage is aggregated per account or project. Visitor/session identifiers and individual visitor events are never returned by the admin API.

### Grant administrator access

1. Find the person's **Clerk user ID** (`user_...`) in the same Clerk instance used by Zappa. Configure `ADMIN_CLERK_USER_IDS` on the **backend** as a comma-separated list of exact user IDs. Empty or absent configuration denies everyone. Email addresses, browser metadata, and project API keys do not grant administration access.
2. Keep the existing Clerk issuer, JWKS, and authorized frontend origins configured. Next.js forwards the signed-in user's verified session to the backend. Every `/api/admin/*` request, including CSV export and requests made directly to the backend origin, checks the allowlist independently. Anonymous/invalid sessions receive 401; authenticated non-admins receive 403. No admin directory response is browser/CDN cached.
3. Restart/redeploy the backend after changing server configuration, then sign in and visit `/admin`. Remove a user ID and redeploy to revoke that person's administrator permission. No database role change or frontend allowlist is needed.

Do not put `ADMIN_CLERK_USER_IDS` or `CLERK_SECRET_KEY` in a `NEXT_PUBLIC_` variable. The current production API is a Cloudflare Python Worker (the older Render deployment is not the active API). Configure these as Worker bindings; `backend/cloudflare_main.py` loads them into the Python environment while preserving the live adapter's asynchronous Clerk key retrieval, request-scoped database lock, and public-sharing configuration. The same FastAPI code also supports ordinary PostgreSQL-backed ASGI hosting. Do not deploy an older adapter over these fixes.

The Worker builds the FastAPI application and registers its routes in global startup, outside incoming requests' CPU budgets. Its unconnected `NullPool` engine resolves Hyperdrive credentials, host, and port through SQLAlchemy's `do_connect` hook inside each request or scheduled handler. Do not move application imports into `fetch`, read `Hyperdrive.host` at global startup, or retain connected sockets across requests. `python -m unittest test_worker_startup test_worker_admin` checks startup without network I/O and fresh connection bindings; local requirements include the production Worker database driver for these checks.

### Synchronize registered users

Local `clerk_profiles.created_at` is the first time the API observed an account, **not** the account's Clerk signup date. To include people who registered but never opened Zappa, apply the additive migration and reconcile the entire Clerk directory before relying on registration totals:

```powershell
cd backend
# Use the existing PostgreSQL database and server-only Clerk credentials.
# CLERK_SECRET_KEY must belong to the production/development instance being counted.
alembic upgrade head
python sync_clerk_users.py
```

Run the migration **before** deploying the new API. Configure `CLERK_SECRET_KEY` in the sync process environment and subscribe the existing `/api/clerk-webhook` endpoint to `user.created`, `user.updated`, and `user.deleted`, with its matching server-only `CLERK_WEBHOOK_SECRET`. Svix signature verification, delivery receipts, timestamp ordering, and deletion tombstones protect the mirror from replayed or out-of-order deliveries. Verified deliveries update the reconciled count as membership changes; webhook delivery lag means this is eventually consistent. Rerun the sync command at least hourly and after webhook outages; it checks the paginated directory against Clerk's user count before marking synchronization ready. Admin endpoints remain GET-only: directory maintenance is performed by the sync command and verified webhooks, not a browser button.

The overview exposes synchronization state and freshness. An incomplete/failed sync must not be interpreted as zero registered users. Compare the reconciled Clerk count with the same Clerk instance's dashboard, not a different test/production instance. Name, primary email, true signup date, last sign-in, and currently available sign-in methods come from Clerk. The original signup method is shown as **Unknown** when there is no reliable historical evidence; linked OAuth providers are not silently relabeled as the original signup method. A missing sign-in timestamp means the account has never signed in or Clerk has not provided it.

On Cloudflare, retain the existing `0 0 * * *` retention trigger and add `15 * * * *` for directory reconciliation. The hourly trigger fetches Clerk pages using Workers I/O and the server-only key, then uses the same reconciliation logic as the CLI. It is bounded to 10,000 accounts; larger directories require the CLI or an increased, reviewed bound. The hourly trigger does not run customer retention. Without verified webhook delivery, new registrations appear after the next successful hourly sync. Counts older than one hour are explicitly marked stale.

**Active users** means accounts making authenticated requests to Zappa during the last seven days, recorded prospectively after this migration and throttled to one timestamp update per minute. It does not count visitors to customers' websites. Event totals are **retained events**, subject to each project's retention window, not all-time accepted-event totals. Signup windows and trend dates use UTC.

System health shows existing database/retention configuration and current rate-limit observations. Retention state held in application memory describes only that running instance; it is not a durable history of every cron job. Historical ingestion errors, rejected-request totals, and failed retention-job counts are explicitly unavailable unless recorded by the existing system. No synthetic historical health charts are generated.

The Users table supports server-side search, filters, sorting, pagination, and filtered CSV export. Exports are bounded, require the same admin session, and neutralize spreadsheet formulas in user-supplied cells. Keep downloaded account exports private.

See the backend admin tests and frontend admin proxy tests for denial, aggregation, synchronization, and export coverage. PostgreSQL integration tests use `TEST_DATABASE_URL` and an isolated schema; never point a test suite at the production database.

## Local setup

Requirements: Node.js 20.9+, a compatible local Python installation, PostgreSQL 14+, and a Clerk application. Create a root `.env.local` for frontend settings and copy `backend/.env.example` to `backend/.env`; there is no root `.env.example` currently. Configure Clerk's publishable/secret keys, issuer and exact authorized frontend origins, and provide a local PostgreSQL `DATABASE_URL`. Export `DATABASE_URL` in the terminal before running Alembic; its migration environment does not load dotenv itself. See the handoff for tested Python versions and the separate Worker toolchain requirement. Keep all secret keys outside browser code and source control. Email/password signup, verification, recovery, Google/GitHub social sign-in (after provider setup), and account management are handled by Clerk; GitHub repository installation is a separate integration.

In one terminal, from `backend`:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-local.txt
$env:DATABASE_URL='postgresql+psycopg://user:password@localhost:5432/Zappa'
alembic upgrade head
uvicorn main:app --reload --port 8000
```

In another terminal, from the repository root:

```powershell
npm install
npm run dev
```

Open `http://localhost:3000/sign-up` to create an account or `/sign-in` to log in. PostgreSQL is required for the existing FastAPI service; SQLite is rejected. Set `DATABASE_URL` to a SQLAlchemy PostgreSQL URL such as `postgresql+psycopg://user:password@localhost:5432/zappa`, then run `alembic upgrade head` from `backend` before starting the API. The API no longer creates or alters tables on startup. Clerk session JWTs are verified by the backend; legacy `Zappa_session` cookies are not accepted. `BACKEND_URL` controls the frontend's API proxy; `FRONTEND_URL`, `CLERK_ISSUER`, `CLERK_AUTHORIZED_PARTIES` and optionally `CLERK_JWKS_URL` configure the API. Never copy provider credentials into source files.

## Tracking

Copy or serve `sdk/Zappa.js` from your site, then initialize it only after any required visitor consent. The public file name, npm package scope, event contracts, project IDs, and `Zappa_` write-key format remain compatibility identifiers, not the customer-facing Zappa wordmark. Configure the project's exact hostname, the write key shown in the dashboard, and the collector URL shown in the dashboard. Before a project accepts events, it must prove domain ownership with a DNS TXT record (`Zappa-site-verification=<token>`) at `_Zappa-verification.<domain>`; the dashboard shows the token and a check button. See [SDK usage and limitations](sdk/README.md). The write key authenticates writes for one project, but it is embedded in client code; treat collector data as untrusted and rotate the key if it leaks.

The dashboard can also create a GitHub pull request for a static HTML file, regardless of hosting provider. This requires a **separate GitHub App**, independent of Clerk account sign-in. Register it in GitHub Developer Settings with callback `http://localhost:3000/api/github-app/callback`, repository permissions Contents: read/write and Pull requests: read/write, and metadata read. Disable webhooks if unused. Set the GitHub App slug, client ID, client secret, and a generated Fernet key in `backend/.env` (see `.env.example`); restart the API. Install the app on selected repositories, then authorize it separately from Clerk account sign-in; repository access is requested only for the selected GitHub App installation. The app user token is encrypted in an HTTP-only browser cookie for one hour; configure HTTPS and `COOKIE_SECURE=true` outside local development. Repository enumeration is limited to 1,000 installations and 1,000 repositories per installation.

Before creating a pull request, deploy Zappa to a publicly reachable HTTPS origin where `/Zappa.js` and `/api/events` work and set `Zappa_PUBLIC_ORIGIN` once on the server. The pull request adds a consent-gated snippet: the site must dispatch `Zappa:consent` after any required consent. Creating the pull request writes a new branch to GitHub; it does not merge or deploy it. Only a root `index.html` is supported currently. Next.js and other non-HTML entry points, Netlify account connections, and edge injection are not implemented yet.

## npm package (ready to publish)

The `@aman-sagar06077/zappa-analytics` package source exports a framework-neutral `init()` API and a Next.js `<Analytics />` component. Source lives in [`packages/zappa-analytics`](packages/zappa-analytics).

```bash
npm install @aman-sagar06077/zappa-analytics # after public npm release
```

```tsx
import { Analytics } from '@aman-sagar06077/zappa-analytics/next';

<Analytics projectId="YOUR_PROJECT_ID" writeKey="Zappa_YOUR_PROJECT_WRITE_KEY" enabled={consentGranted} />
```

For a JavaScript site, import `init` from `@aman-sagar06077/zappa-analytics`, pass the project ID and write key, and call `track()` for custom events. Only initialize analytics when the site's consent policy permits it.
### Vercel Git settings (experimental)

Register a separate connectable-account integration in Vercel with Project read/write access and redirect URL `http://localhost:3000/api/vercel/callback` for local testing. Set `VERCEL_INTEGRATION_SLUG`, `VERCEL_INTEGRATION_CLIENT_ID`, `VERCEL_INTEGRATION_CLIENT_SECRET`, and an independently generated `VERCEL_TOKEN_KEY` in `backend/.env`, then restart the API. Use the Vercel panel in Zappa to authorize the integration and link a project. Access tokens are encrypted server-side. Disconnecting removes Zappa's stored token and project mappings but does not uninstall the integration at Vercel. Settings are read and written against the linked Vercel project. Inherited team settings are identified separately from project overrides. Project discovery is currently limited to the first 100 projects. Deploy hooks use Vercel's project API, but the published integration scope list does not explicitly include those endpoints; Vercel may deny access. Hook URLs are secrets shown only at creation. Concurrent edits in Vercel can race with Zappa updates. This integration needs a real Vercel integration registration and end-to-end verification before production use.

## Tests

```powershell
node --test sdk/Zappa.test.cjs
cd backend
$env:TEST_DATABASE_URL='postgresql://user:password@localhost:5432/Zappa_test'
python -m unittest test_api -v
```

The backend suite creates an isolated PostgreSQL schema per run and drops it afterward. It refuses to run against the production `DATABASE_URL` or SQLite.

## Current limitations

See [collector API behavior](docs/api.md), [migration status and rollout steps](docs/migrations.md), and the [production deployment checklist](docs/production-checklist.md) before changing the live service.

Country is unknown until the Vercel proxy and `GEO_FORWARD_SECRET` are configured; public ingestion always ignores country headers. Sessions are computed server-side: a new session starts after 30 minutes without an event from the same visitor (`SESSION_IDLE_MINUTES`, default `30`) or at a UTC day boundary. A client-supplied session ID is ignored for that decision. The API records session start/last activity, entry/exit path, and pageview count. Session duration remains approximate. Changing retention updates the setting; `python backend/expire.py` and `POST /internal/retention` delete expired events and session summaries and log counts per project. The API also runs a pass 30 seconds after startup and every 24 hours (`RETENTION_INTERVAL_HOURS`, default `24`), so the hosted deployment needs no external cron. Event ingestion uses durable fixed-window counters in the shared database: `RATE_LIMIT_IP_PER_MINUTE` defaults to `120` and `RATE_LIMIT_PROJECT_PER_MINUTE` defaults to `600`. Ingestion drops requests whose `User-Agent` identifies a crawler, monitor, or automation client (`FILTER_BOTS`, default `true`). Alembic baseline migrations are present; run `alembic upgrade head` before starting the API. Security review, Vercel integration, and full OAuth/production deployment verification remain outstanding. Custom event properties are indexed per event and filterable by key/value through `/api/projects/{id}/events` and `/api/projects/{id}/summary`; `/api/projects/{id}/properties` lists observed keys, types, and top values. A basic two-step, ordered-session funnel is available through `/api/projects/{id}/funnel` and the dashboard Funnel section. Backups need a deletion and retention policy. Public analytics collection requires a per-project write key, but the key ships in client code, so it cannot prevent a determined caller from forging events for that project. Project creation is restricted to authenticated users. Domains must pass DNS TXT ownership verification before their events are accepted; add the TXT record at `_Zappa-verification.<domain>` (existing root TXT records remain supported). Verification checks are limited to 5 per user and project per minute by default (`VERIFY_LIMIT_PER_MINUTE`); once verified, a project stays verified until it is deleted.


### Country geolocation deployment


Set `MAXMIND_ACCOUNT_ID` and `MAXMIND_LICENSE_KEY` as server-only environment variables on Render to download and refresh the local GeoLite2 Country database (updates every seven days by default); set `GEOIP_DATABASE_PATH` if the default path is unsuitable. The API looks up country locally; it never uses a country header, sends visitor IPs to MaxMind for per-event lookups, or stores the IP. Follow MaxMind's database license and attribution terms. Set `BACKEND_URL` on Vercel to the HTTPS Render origin and the same high-entropy `GEO_FORWARD_SECRET` on Vercel and Render. This secret protects forwarding of the client IP over `/internal/events`. The proxy reads the standard `X-Forwarded-For` client IP supplied by the Vercel edge and sends it to the backend as `X-Zappa-Client-IP`. The backend `/health` endpoint reports whether forwarding, the database, and automatic database updates are configured. Local development without the proxy secret uses the public endpoint; its country is only resolved if the backend directly sees the public client IP.

### UI credits

The timeline duration uses the Animated Counter from [Rare UI](https://rareui.com).
