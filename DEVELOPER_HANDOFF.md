# Zappa developer handoff

Last original snapshot: **2026-12-31 11:47 UTC**. Treat the deployment IDs and original email blockers below as historical. **For the 2027-01-01 email-flow implementation and current verified DNS/provider setup, read [EMAIL_FLOWS.md](EMAIL_FLOWS.md) first.** The Cloudflare zone is now active, the Resend domain has a new ID, and the lifecycle flows are implemented. Recheck live configuration before changing it.

## Start here

1. Read this file, [README.md](README.md) and [AGENTS.md](AGENTS.md).
2. Pull `main` from https://github.com/AmanSagar0607/Zappa.
3. The latest application release covered here is **`d57584f31e862e1966f2292ea10ab97649ad91ca`**. This handoff is a later documentation-only commit.
4. The UI redesign and query optimizations are deployed. Lifecycle email implementation/configuration is described in the newer [email runbook](EMAIL_FLOWS.md), which supersedes the original setup blockers below.
5. Never copy credentials from an old conversation into code. Obtain current credentials through the owner's secret manager/provider dashboards. No password or private API key belongs in this handoff.

## Production map

| Component | Active location / identifier |
| --- | --- |
| Website | https://www.zappa.in (`https://zappa.in` redirects here) |
| Frontend | Next.js on Vercel, project `zappa` |
| Vercel project ID | `prj_WqQi6xOGuu57qYBfYI6mXj2l8DIV` |
| Vercel team ID | `team_jphJWbyfcq7FLmJ10scetDU9` |
| Current frontend application deployment | `dpl_294cHPPgCXxExMBUAt769H2MLGH1`, READY, application commit `40cce7a`; later docs-only deployments may supersede it |
| **Active API** | **Cloudflare Python Worker `crease-api`**, https://crease-api.amansagar0307.workers.dev |
| Cloudflare account ID | `3bc484137cfa186e8c32b9912fc0b860` |
| Current API version | `241b9d4f-b75f-4c18-9dc0-acbb39d32ac7` (email flows and private sending configuration) |
| Database | Neon PostgreSQL through Cloudflare Hyperdrive |
| Neon project / branch | `red-truth-68796652` / `br-ancient-king-a1nlqrun` |
| Database name | `neondb` |
| Hyperdrive config | `crease-db`, ID `fd58c97c0ec042c3a29cc70abe6696b3`, Worker binding `HYPERDRIVE` |
| Database migration | `0019_email_flows`, already applied in production |
| Authentication | Clerk; admin access uses exact verified Clerk user IDs in server configuration |
| Email provider | Resend; sender intended as `Zappa <hello@zappa.in>` |

**Render is not the active production API.** Adding a secret to the older Render service will not configure the Cloudflare Worker used by the website.

`backend/wrangler.jsonc` currently names `Zappa-api`, which differs from the live Worker `crease-api`. Do not blindly deploy that file's default target or create a replacement Worker. Confirm the intended live Worker and preserve its bindings.

## Owner-approved email sender policy

Use this mapping for current and future email work:

| Email event | Sender / address | Implementation status |
| --- | --- | --- |
| Waitlist confirmation | `hello@zappa.in` | Implemented; live controlled test confirmed delivered, duplicate prevented |
| Early access invitation | `hello@zappa.in` | Implemented with admin preview/approval and expiring signup links |
| Product launch announcement | `hello@zappa.in` | Implemented; requires public access and configured public business mailing address |
| Waitlist position update | `notifications@zappa.in` | Implemented using recorded signup order and subscribed/uninvited counts |
| Customer enquiries | `support@zappa.in` | Support form implemented; existing Cloudflare forwarding to the owner's verified destination confirmed |

The existing confirmation uses `RESEND_FROM_EMAIL=Zappa <hello@zappa.in>`. When the other outbound flows are implemented, select their sender explicitly from this policy rather than changing the confirmation's sender globally. This table is a sender policy, not evidence that the planned workflows or mailboxes exist. Do not send launch campaigns, invitations or position updates to existing addresses merely because the mapping is documented. Preserve consent and any unsubscribe requirements for the relevant future workflow; do not invent waitlist positions.

## Email follow-up and historical setup reference

The key/domain blockers in the next subsection were resolved in the 2027-01-01 release; do not recreate configured resources based on this historical snapshot. Read [EMAIL_FLOWS.md](EMAIL_FLOWS.md) for current deployment evidence. The remaining owner configuration is the public mailing address for launch-announcement footers.

### Historical blockers (resolved; preserved for diagnosis)

- Active Cloudflare `crease-api` has `RESEND_FROM_EMAIL=Zappa <hello@zappa.in>` but **no `RESEND_API_KEY` binding**. Both the latest-version API and script settings were checked. The owner's report that a key was added did not match the inspected active Worker configuration.
- A previously supplied key was rejected by Resend with HTTP 401 during a send check. It was **not** installed or committed. Do not reuse it.
- Resend domain `zappa.in`, ID `c5e87133-e0c6-4dba-8fa4-0fdd070e6dae`, is `not_started`, with sending enabled but domain verification incomplete.
- Public DNS contains none of the required Resend records below.
- Authoritative nameservers are `ns09.domaincontrol.com` and `ns10.domaincontrol.com` (GoDaddy DNS). The Cloudflare zone for `zappa.in` is **pending**, not authoritative. Adding records only to that pending zone will not publish them.
- At the last check, the application email outbox had no rows and Resend listed no sent emails. No successful end-to-end waitlist email delivery has been demonstrated.

### Finish configuration

1. In [Resend Domains](https://resend.com/domains), open `zappa.in` and copy its **current** DNS values. The last inspected required records were:

   | Type | Host in GoDaddy | Value |
   | --- | --- | --- |
   | TXT | `resend._domainkey` | Copy the complete current DKIM `p=...` value from Resend |
   | CNAME | `rsend` | `rsend-apne1.forge.rmta.net` |
   | CNAME | `send` | `send.forge.rmta.net` |

   Publish them at the authoritative DNS provider, then click Verify in Resend and confirm verified sending. Preserve unrelated website/mail DNS records. A nameserver migration is not required for this task.
2. Create a Resend API key with **Sending access** restricted to verified `zappa.in`. Copy its complete value once.
3. In the Cloudflare account above, open **Workers & Pages → crease-api → Settings → Variables and Secrets**. Add `RESEND_API_KEY` as **Secret**, paste the complete value without surrounding quotes, and Deploy. Keep `RESEND_FROM_EMAIL` as the existing Text binding.
4. Re-read the active Worker's settings/version and confirm that the exact key name exists as a secret. Never print its value.
5. Test the **application path**, not just a separate MCP `send_email` call: submit a fresh controlled address at https://www.zappa.in/waitlist, with consent. Use an owner-approved address or Resend's documented test recipient; avoid emailing unrelated users or creating random production signups.
6. Confirm signup persistence, an outbox `sent` row with a Resend message ID, and the matching message in Resend. `sent` means accepted by Resend, not proof of inbox delivery. For real mailbox delivery, check the provider event and recipient mailbox separately.
7. Repeat the same signup and confirm no second confirmation is queued/sent. Missing-key pending rows retry on the existing hourly maintenance trigger after configuration is fixed. Permanently failed rows do not automatically reset; inspect their cause before considering any manual retry.

Keep Resend open/click tracking disabled for this transactional stream. Current inspected `zappa.in` settings have both disabled. Do not add marketing campaigns or backfill historical waitlist addresses as part of testing.

References: [Resend API keys](https://resend.com/docs/dashboard/api-keys/introduction), [domain verification](https://resend.com/docs/dashboard/domains/introduction), [Cloudflare secrets](https://developers.cloudflare.com/workers/configuration/secrets/).

## What is implemented

### Waitlist design

- `/waitlist` uses a static alpine-sunset hero, rounded inset frame, centered Geist typography, natural responsive wrapping and a pill CTA linking to the existing email form.
- The requested official 21st Summit/Team Management template was downloaded and adapted. Original MIT source and attribution are retained under `team-management-saas-landing-page/`; see its `ZAPPA-ADAPTATION.md`.
- Original generated background: `public/images/zappa-alpine-sunset.png`.
- No floating animated screenshots or crowd animation should be restored without a new owner request.
- Main UI files: `components/originkit/ui/cta-02/section-cta.tsx`, its CSS module, and `app/waitlist/WaitlistForm.tsx` / `waitlist.module.css`.
- Preserve both themes, required consent, error handling and the success message: “You’re on the list! We’ll email you when early access opens.”

### Launch settings and admin access

- `/admin/launch` manages public waitlist mode and lists consented waitlist emails.
- **Public waitlist mode:** signed-out public visitors see `/waitlist`; existing signed-in customers retain dashboard access; admins retain admin access.
- Launch mode lives in `platform_launch_settings`, migration `0017_launch_settings`. Reads are uncached so changes do not require a redeploy. If the launch-mode API is unavailable, the public gate fails open.
- Entry points: `proxy.ts`, `backend/launch_settings.py`, `app/admin/launch/`, `app/api/admin/launch/`.
- Admin endpoints verify Clerk JWTs and the exact server-side `ADMIN_CLERK_USER_IDS` allowlist. UI-only gating is insufficient. Do not add an admin password to source or bypass Clerk.
- Other admin pages cover overview, users, user detail, projects and current system-health observations. Launch settings are the explicit owner-write exception to otherwise read-only administration.
- Clerk directory sync: `backend/sync_clerk_users.py`, `backend/admin_identity.py`, verified Clerk webhooks, and the hourly Worker trigger. Follow README for details and the 10,000-user bound.

### Waitlist email implementation

- `app/api/waitlist/route.ts` bounds and forwards the request to FastAPI.
- `backend/main.py::join_waitlist` validates email/strict consent and rate limits, then atomically inserts a new signup and an email-outbox entry. The signup response stays 202 if the provider is unavailable after commit.
- `backend/waitlist_email.py` contains the branded HTML/plain-text message, atomic claims, stable Resend idempotency key and retry policy.
- `backend/migrations/versions/0018_waitlist_email.py` adds `waitlist_email_outbox`. No old addresses are automatically enqueued.
- Duplicate addresses do not enqueue another welcome email. Retryable network/429/5xx failures have at most five attempts within 23 hours of the first attempt. Permanent provider errors stay failed for review.
- On ordinary ASGI hosting, the queue polls each minute. Cloudflare uses native asynchronous Worker fetch and retries through the existing hourly maintenance trigger.
- Log entries contain sanitized failure categories rather than recipient addresses, provider bodies or credentials.

### Hyperdrive query optimizations

- Homepage cards use `/api/projects/{id}/summary?compact=true`, retaining project ownership and timezone/date rules while skipping unused full-report queries.
- Cards refresh once per minute while visible, without opening one live DB-polling stream per card.
- Backend live polling changed **2s → 10s** (80% fewer scheduled polling attempts per open stream, not a measured account-wide saving).
- Main dashboard event-driven refresh is throttled to 30 seconds. Hidden tabs pause their streams. Live activity keeps its durable cursor on reconnect.
- Installation polling changed to 30 seconds and skips hidden tabs.
- Relevant files: `backend/main.py`, `app/dashboard/HomeDashboard.tsx`, `DashboardView.tsx`, `LiveActivity.tsx`.
- Ingestion was not sampled, disabled or changed by this optimization.
- The owner received a Hyperdrive 91%-of-100,000 daily-query alert. Do not interpret it as 100,000 website visits. Reads and writes consume the budget; reducing SQL traffic is different from making each query faster. [Current Hyperdrive pricing](https://developers.cloudflare.com/hyperdrive/platform/pricing/) documents the free cap/reset and paid-plan behavior. No plan upgrade was performed.

### Crawler response status

- `cloudflare/crawler-response-worker/` contains the response-aware collector deployed as `zappa-crawler-response` on proxied `amansagar.in/*` and `www.amansagar.in/*`.
- It forwards the original request, observes the real origin response status and sends observations through service binding `ZAPPA_API` to `crease-api` using a private project-scoped `crawlers:write` key.
- Keep the old portfolio Next.js crawler collector disabled (`ZAPPA_CRAWLER_KEY` empty) to avoid duplicate zero-status observations. Browser analytics remains independent.
- Historical `0` statuses remain unknown; never invent replacements. Bot names based on User-Agent matching are not verified provider identities or proof of 100% crawler coverage.
- Follow that directory's README for routes, bindings, rollback and tests.

### Existing reporting and sharing

- Public sharing/embed pages and visitor charts are implemented; the chart work uses the existing `liveline` dependency. Relevant files include `app/share/TrafficSparkline.tsx`, `app/share/traffic-chart-data.ts`, `app/api/public/insights/route.ts` and `backend/public_sharing.py`.
- Preserve saved public-sharing permissions, scoped public tokens, signed/session-protected management routes and `SHARE_CARD_SECRET`. Do not make a project public merely to test its graph.
- Overview wording was corrected to distinguish unavailable/missing report activity from a feature that is not configured. Conversion goals, UTM campaign activity and verified payment revenue remain separate concepts; browser events must not be relabeled as verified revenue.

## Important operational constraints

- **Preserve the Worker CPU/startup fix:** preload/register FastAPI globally, outside incoming request CPU budgets. Do not import/build the full app inside `fetch`.
- **Preserve Hyperdrive I/O scope:** create only an unconnected `NullPool` engine globally; resolve credentials/host/port through SQLAlchemy `do_connect` in request/cron scope. Do not read `Hyperdrive.host` globally or reuse connected sockets across requests.
- Keep asynchronous Worker Clerk JWKS retrieval, request-scoped DB locking, existing secrets/service bindings and targeted placement (`aws:ap-southeast-1`).
- Keep cron triggers `0 0 * * *` for retention and `15 * * * *` for directory/email maintenance. The hourly trigger must not run daily retention more often.
- `FRONTEND_URL` was corrected in production to **`https://www.zappa.in`** after live waitlist POSTs returned 403. Preserve it. The public apex redirects to `www`.
- `CLERK_AUTHORIZED_PARTIES` includes the exact production origins. Keep Clerk keys server-side and preserve `SHARE_CARD_SECRET`, geography-forwarding secrets, integration encryption keys and `HYPERDRIVE`.
- Adding a new server env name requires mapping it in `backend/cloudflare_main.py::configure_environment`; a local `.env` alone does not configure production Workers.
- Existing launch-mode/auth/ingestion checks must remain in place; do not fix a 403 by broadly removing origin checks or authentication.

## Known unfinished work / follow-up checks

1. Set the owner-provided public `EMAIL_POSTAL_ADDRESS` before launch-announcement sends. The email key/DNS blockers are resolved and confirmation/support delivery tests passed; see the email runbook. Validate the authenticated campaign UI with an owner session before sending real batches.
2. **Admin monitoring expansion is not completed.** Historical Cloudflare error counts, CPU-limit counts, ingestion success rates and durable retention-job history were requested earlier but are not implemented. `CLOUDFLARE_ANALYTICS_TOKEN` / `CLOUDFLARE_ACCOUNT_ID` bindings alone do not constitute a finished feature. Do not claim historical metrics from process-local counters. Current system health explicitly describes its observation limits.
3. The launch mutation proxy now forwards the validated `Origin` header; the earlier missing-Origin defect was fixed in `40cce7a`. Keep the strict backend origin policy. An authenticated owner-browser check of settings/campaign controls remains separate from the completed backend/proxy tests.
4. Monitor real Hyperdrive usage after deployment; no account-wide reduction percentage was measured. The hard daily cap still exists unless the owner changes plans.
5. Existing tests prove important auth/data boundaries but are not a guarantee that every production feature has been manually exercised.

## Local development

Use Node compatible with installed Next.js (20.9+; production currently uses Node 26). Local backend tests were run with Python 3.13 and PostgreSQL 17. The Worker project's `pyproject.toml` separately declares Python >=3.14; preserve the Worker toolchain/runtime requirements.

```powershell
git clone https://github.com/AmanSagar0607/Zappa.git
cd Zappa
npm ci
```

There is currently **no root `.env.example`** despite older README wording. Create an ignored `.env.local` for local frontend settings, obtaining Clerk configuration from the owner:

```dotenv
BACKEND_URL=http://127.0.0.1:8000
NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY=<your-local-clerk-publishable-key>
CLERK_SECRET_KEY=<your-local-clerk-secret>
```

Review `lib/clerk-config.ts` and the root layout for optional public analytics settings. Do not point local analytics/tests at a customer project by accident.

In a backend terminal:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-local.txt
Copy-Item .env.example .env
# Edit ignored .env with LOCAL database and Clerk configuration.
# FRONTEND_URL and CLERK_AUTHORIZED_PARTIES must match the local browser origin.
# Supply DATABASE_URL securely; do not use the production database for tests.
alembic upgrade head
uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

For Alembic, ensure `DATABASE_URL` is exported in the terminal environment; its migration environment reads that variable rather than loading `.env` itself. `main.py` loads dotenv when the application starts. Local database URLs use PostgreSQL with `psycopg`; SQLite is only used by isolated unit-test harnesses, not the application database.

In the frontend terminal:

```powershell
npm run dev
```

Use http://localhost:3000/waitlist and http://localhost:3000/sign-in. Register the same exact localhost origin in the chosen Clerk application and backend settings. The previous machine's local preview used port 3107, but its running processes and untracked files are not a dependency for another developer.

## Validation

Last application release passed **60 frontend tests + production build** and **70 backend tests**, with backend migration/integration checks against an isolated local PostgreSQL schema. The new compact-summary test confirms reduced SELECT count, matching totals and denied access to another owner's project. Email tests cover atomic persistence, deduplication, missing configuration, retries, lease claims and Worker transport.

```powershell
# Repository root: includes the frontend tests, TypeScript and production build
npm run build

# Backend terminal: TEST_DATABASE_URL must name an ISOLATED local/test Postgres DB.
cd backend
$env:TEST_DATABASE_URL='<isolated-test-postgresql-url>'
$env:RESEND_API_KEY=''
.\.venv\Scripts\python.exe -m unittest test_api test_waitlist_email test_launch_settings test_worker_startup test_worker_admin -q

# Standalone response-aware crawler collector
node --test ../cloudflare/crawler-response-worker/test.mjs
```

`test_api.py` creates and drops a randomly named schema in its test database. Never supply the production URL. Empty Resend configuration prevents real email during these tests. Tests and generated build metadata should not commit credentials or local data files.

## Release / push workflow

1. `git fetch origin main`; inspect changes and reconcile any newer main commits.
2. Run the relevant checks above. Read installed Next.js docs before framework edits as required by `AGENTS.md`.
3. Stage only intentional source/docs/assets. Exclude `.env*` secret files, `.next`, `node_modules`, virtualenvs, local Postgres data, screenshots/logs/test artifacts under `output/`, and generated-only `next-env.d.ts` changes. The tracked `backend/.env.example` contains names/examples only.
4. Commit on a branch, then merge/push the reviewed result to `main` through the owner's authorized workflow. Never force-push over someone else's work. Example for a clean fast-forward release whose branch already includes latest main:

   ```powershell
   git add <explicit-reviewed-files>
   git diff --cached --check
   git commit -m "Describe the change"
   git push origin HEAD:main
   ```

5. Apply any new backend migrations **before** deploying code that uses their tables. Production is already at `0018_waitlist_email`; do not recreate that table or rerun hand-written migration SQL blindly. Use Alembic or a reviewed equivalent transaction and verify the revision.
6. Deploy the active Cloudflare API and preserve live configuration. The last successful release used the connected Cloudflare MCP API:
   - GET `/accounts/{account_id}/workers/workers/crease-api/versions/latest?include=modules`.
   - Verify the current version and compare existing application source before replacing it; stop/reconcile if someone else has deployed changes.
   - Preserve the **entire existing module array** (roughly 3,900 modules, including packaged Python dependencies). Replace changed application modules by name and add new modules. For release `d57584f`, these were `main.py`, `cloudflare_main.py` and new `waitlist_email.py`, all `text/x-python` with base64 content.
   - PATCH `/accounts/{account_id}/workers/workers/crease-api/versions/latest?deploy=true` with the complete merged module array. Do not replace the full array with only three files.
   - For settings, use the `env` merge map to change individual bindings while preserving unrelated secrets; a `bindings` array replaces the whole binding set. Never print/write secret values. Preserve placement, compatibility configuration and all existing integration bindings.
   - Confirm the new version serves the intended traffic. A source commit alone does **not** deploy this API. A fresh dependency/toolchain build needs a properly verified Python Worker build/deploy workflow, not a guessed vanilla JavaScript Wrangler command.
7. Vercel is Git-connected: pushing main created the production deployment automatically in the last release. Check its commit SHA, READY state and aliases (`www.zappa.in`, `zappa.in`). Avoid creating duplicate deployments when one is already building. If manual deployment is needed, select the `zappa` project/team above, not the portfolio project or a different account.
8. Smoke-test live behavior and document exact deployment/version IDs. Configuration-only fixes may create API versions later than the application commit, as happened with the canonical origin correction.

## Live smoke checks

- `GET https://crease-api.amansagar0307.workers.dev/health`: 200, database connected.
- `GET /openapi.json`: compact summary query parameter exists; this checks deployed API shape, not authenticated report correctness.
- `GET https://www.zappa.in/waitlist`: 200, new mountain hero/Geist layout and form.
- Anonymous browser navigation to `/`: 307 to `/waitlist` while waitlist mode is on. Use real browser-navigation headers; Clerk may conceal protected paths differently for generic HTTP clients.
- `https://zappa.in/`: 308 to `https://www.zappa.in/`.
- Invalid waitlist POST with `Origin: https://www.zappa.in`: 422 email validation, **not** 403. Use deliberately invalid email + false consent to avoid creating a test signup.
- The same POST with an untrusted Origin: 403.
- Protected admin/API routes remain protected; do not publish visitor-level customer data in platform admin.
- Test real waitlist delivery only after key/domain prerequisites are verified, with a controlled recipient, and inspect both the outbox and Resend outcome.

Useful aggregate database inspection (no recipient addresses returned):

```sql
SELECT version_num FROM alembic_version;
SELECT status, last_error, COUNT(*) AS confirmations,
       MAX(created_at) AS latest_signup, MAX(sent_at) AS latest_accepted
FROM waitlist_email_outbox
GROUP BY status, last_error;
```

## Rollback notes

- Record the current frontend deployment and API version before a release. Vercel frontend rollback and Cloudflare API rollback are separate operations.
- API version before application release: `2964db88-5ed3-4d80-8c26-2d0402dc0cbe`. Avoid losing the later canonical-origin setting or unrelated secrets when rolling back.
- Migration 0018 is additive; rolling back application code does not require deleting waitlist signups or the outbox. Do not drop production tables/data automatically.
- Retain the established CPU/startup and Hyperdrive request-scope fixes even if reverting a feature.

## What not to claim

- “All emails work” until an application signup is accepted by Resend and the intended delivery outcome is checked.
- “All bots are verified” or “100% crawler coverage.”
- “Historical monitoring is complete” when only current-instance observations exist.
- “The free Hyperdrive cap is removed” after a code optimization.
- “A key is configured” based solely on its existence in a different provider/account/service.

### Public waitlist host and launch override

Attach `waitlist.zappa.in` to the same Vercel project as `www.zappa.in` (no domain-level redirect). Its root internally renders `/waitlist`. Anonymous visitors to the app are redirected there while waitlist mode is on. Existing authenticated customers and admins retain normal access; the waitlist host sends login/dashboard routes to `www.zappa.in`.

Set server-side Vercel environment variable `ZAPPA_LAUNCH_MODE=waitlist` to force waitlist mode, or `ZAPPA_LAUNCH_MODE=production` to open the app. Vercel environment edits require a new deployment. Remove this override to use Admin → Launch settings for changes without redeploying. Localhost stays on `/waitlist`.

The public signup response includes `already_registered`; repeated submissions retain their original queue place and do not enqueue another welcome email. The UI directs them to the existing confirmation. The backend accepts the dedicated host origin only for public waitlist/support submission, never for authenticated account mutations.

## Business identity and email footer

Public identity is stored in `platform_business_settings` (migration `0020_business_identity`). Admin → Launch settings → Public business identity configures brand, legal operator, public privacy/support emails, and optional public mailing address. Defaults: Zappa; Aman Sagar; hello@zappa.in; support@zappa.in; blank address. A blank address is shown as pending only in admin and omitted from public pages and emails. No placeholder is sent. `EMAIL_POSTAL_ADDRESS` is superseded by this central setting.

The public `/privacy` page and new email footers use this identity. The dedicated waitlist host remains active, with the earlier mountain design restored. Authenticated admin GET/PATCH `/api/admin/launch/business` requires platform admin authorization; `/api/business-info` returns only the five deliberately public fields.

All three admin campaign kinds remain blocked while the postal address is missing; the dispatcher checks again before sending queued campaigns. Identity changes invalidate stale campaign previews/queued snapshots so an old address is not sent. New transactional waitlist confirmations and support forwarding remain enabled; Clerk authentication emails are unchanged. Existing provider credentials and sender mailboxes are unchanged. No campaign was sent by this release.

### Waitlist CPU incident — 2027-01-01

A live signup request on `crease-api` version `bfc3ace8-04bc-4058-a5d1-413b15c77d07` was terminated with `outcome=exceededCpu`, response 503, and 277 ms recorded CPU time before the signup transaction committed. Subsequent requests succeeded; this does not establish reliability. The Cloudflare API rejected an explicit 1000 ms budget with error 100328: CPU limits are unsupported on this account's Workers Free plan. No plan was upgraded and no CPU configuration was deployed. Cloudflare documents Free HTTP CPU at 10 ms, with limited burst flexibility: https://developers.cloudflare.com/workers/platform/limits/#cpu-time .

To resolve the capacity mismatch, enable Workers Paid and deploy a new backend version with an explicit budget, then test a fresh signup and confirm its one email delivery and duplicate handling. Alternatively move signup processing to a server runtime with adequate CPU, preserving its atomic signup/outbox transaction, consent, rate limiting and idempotency. Do not label retries or warm-request successes as a complete CPU fix. The frontend mobile `Log in` label now has nowrap/shrink protection and was verified at 320 px without horizontal overflow.
