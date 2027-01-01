# Zappa email flows

This runbook supersedes the older email-setup snapshot in `DEVELOPER_HANDOFF.md`. No private provider key, webhook secret or private forwarding destination belongs in source control.

## Verified production release — 2027-01-01

- Application commit: `40cce7a6bf1619eec2edf768c0e4de9f8d188459` on `main`.
- Vercel production deployment: `dpl_294cHPPgCXxExMBUAt769H2MLGH1`, READY.
- Cloudflare API version: `241b9d4f-b75f-4c18-9dc0-acbb39d32ac7`; migration `0019_email_flows` applied.
- Private sending key, webhook secret and support destination are installed; delivery is enabled. The verified domain has open/click tracking disabled.
- A live signup using Resend's controlled `delivered@resend.dev` test address returned 202. Its confirmation is `sent`, attempts=1, and Resend reports `delivered`. Repeating the signup did not send a duplicate.
- That diagnostic member was unsubscribed through the live public endpoint (200), so later campaigns exclude it. Its clearly identifiable test signup remains in admin history; do not interpret it as a new customer or delete unrelated signups.
- One labelled support-form configuration test was accepted and Resend reports it delivered to the owner-configured inbox. Cloudflare's direct-address forwarding rule was independently inspected and points to that same verified destination.
- New admin email endpoints reject anonymous requests with 401; unsigned provider webhooks return 400. API health is 200/database connected.
- No customer invitations, position updates or launch campaigns were sent as part of deployment. Authenticated campaign UI and valid-token Clerk signup remain separate owner-session acceptance checks.
- **Still required:** owner-provided `EMAIL_POSTAL_ADDRESS`. Launch announcement sending stays blocked until this is configured, a fresh preview is prepared and public access is open.

## Implemented flows

| Flow | Sender | Trigger |
| --- | --- | --- |
| Waitlist confirmation | `hello@zappa.in` | New consented signup, once |
| Early access invitation | `hello@zappa.in` | Admin previews and explicitly approves a batch |
| Product launch announcement | `hello@zappa.in` | Admin approves a batch after opening public access and configuring the public mailing address |
| Waitlist position update | `notifications@zappa.in` | Admin approves an update; at most one logical update per address per UTC day |
| Support form enquiry | `support@zappa.in` | Visitor explicitly submits `/support`; delivered to the server-configured owner inbox, with customer Reply-To |
| Direct mail to `support@zappa.in` | Customer's original sender | Existing Cloudflare Email Routing forwards to the owner's verified destination; incoming MX routing is not changed to Resend |

No campaign is sent just because code is deployed, launch mode changes or a draft is previewed. Existing historical signup addresses are not automatically sent welcome messages. The migration creates member metadata, not email deliveries.

## Owner controls

Open **Admin → Launch settings → Waitlist emails**. Choose the event and a maximum batch size of 1–100, preview the exact recipient list and example content, tick the confirmation checkbox, then send. Preview links/content are specific to their recipient; the preview displays the first example. Drafts expire after 15 minutes. Repeated approval clicks and competing previews cannot send the same logical delivery twice.

Launch announcements remain blocked while public waitlist mode is enabled or `EMAIL_POSTAL_ADDRESS` is empty. The owner must supply an appropriate public business mailing address; the application does not invent one. Set it before creating the announcement preview. Changing the address requires a fresh preview.

All lifecycle campaigns require an authenticated backend admin. `app/api/admin/launch/emails/forward.ts` validates origin, body size, event type, batch size and campaign path; FastAPI rechecks the verified admin role. Admin history uses provider-accepted counts, not a claim of inbox delivery. Signed-in customer dashboard access remains unchanged.

## Preferences and invitation access

- Actual signup order is recorded by `waitlist_members.position`; migration backfill orders old signups by consent timestamp/email. Position emails distinguish the recorded signup number from the number of subscribed, not-yet-invited people ahead. They promise neither an access date nor guaranteed priority.
- `/waitlist/preferences?token=...` is a public, no-referrer confirmation page. GET does not unsubscribe, avoiding accidental changes from email scanners.
- `POST /api/waitlist/unsubscribe?token=...` accepts the opaque 64-hex preference token without a login. This also supports the email's one-click unsubscribe headers. Tokens authorize only preference changes, not admin access. Queued campaigns are cancelled and unsubscribed members are checked again before sending.
- `/early-access?token=...` validates the separate opaque invitation token on the server before displaying Clerk signup. The invitation becomes usable after Resend accepts that invitation and expires after 30 days. It does not bypass backend admin authorization. Existing signed-in users can use their dashboards.
- Repeated signup does not clear an unsubscribe or silently subscribe someone again.

## Server configuration

Configure the **Cloudflare Python Worker `crease-api`**, not the old Render service. The active API is `https://crease-api.amansagar0307.workers.dev`.

| Variable | Type | Purpose |
| --- | --- | --- |
| `RESEND_API_KEY` | Secret | Sending-only key scoped to verified `zappa.in` |
| `RESEND_FROM_EMAIL` | Text | `Zappa <hello@zappa.in>` for confirmation |
| `RESEND_DELIVERY_ENABLED` | Text | `true` after verifying domain/key; `false` retains jobs without attempting delivery |
| `RESEND_WEBHOOK_SECRET` | Secret | Verify Resend bounce/complaint/suppression events |
| `SUPPORT_INBOX_TO` | Private server configuration | Owner-approved, verified forwarding destination; never published in public UI |
| `EMAIL_POSTAL_ADDRESS` | Text | Public business mailing address for campaign footer; required for launch sends |
| `FRONTEND_URL` | Text | `https://www.zappa.in`; must match the validated browser Origin |

The Worker adapter maps these into the Python environment. Local `.env` files do not configure the deployed Worker. Preserve the remaining live bindings, targeted placement and CPU/startup fixes.

## Provider and DNS state

On 2027-01-01 the owner recreated the Resend domain as ID `36826d6f-9de4-469f-9bfd-32a204172962`; the old ID in the December handoff no longer exists. DKIM, return-path and sending records are verified. Open/click tracking is disabled to match the no-tracking-pixels promise.

The Cloudflare zone for `zappa.in` is now **active**. Its existing MX records use Cloudflare Email Routing, and the support/hello/notifications aliases already forward to the owner's verified destination. Preserve this setup. Resend receives no incoming mail in this design, so no full-access receiving API key or Resend MX change is needed.

The domain-scoped key created for the application is named **Zappa production email flows**. Its value is stored only in Worker secret configuration. The provider webhook targets `/api/email/webhook` and subscribes to `email.bounced`, `email.complained`, and `email.suppressed`. It verifies raw request bytes with the existing Svix library and deduplicates event IDs; it is not an unsigned public management endpoint.

## Queue and scheduled processing

Migration **0019_email_flows**, following 0018, adds member metadata, campaign drafts, a lifecycle outbox, support enquiries, webhook receipts, and immutable confirmation payload snapshots. Apply it before deploying the code.

Both queues save messages before delivery, use atomic leases, stable Resend idempotency keys and at most five attempts within 23 hours of the first attempt. Temporary errors back off; provider rejection/permanent failure requires operator review. Do not reset failed messages blindly after the idempotency window. Provider outages stop the current processing batch rather than holding ingestion behind repeated timeouts.

Keep the existing Cloudflare schedules and add an **email-only** tick:

| Cron | Work |
| --- | --- |
| `*/5 * * * *` | Process bounded email queues only; returns before retention/directory sync |
| `15 * * * *` | Existing hourly directory reconciliation plus email processing |
| `0 0 * * *` | Existing retention/directory maintenance plus email processing |

Deploy the updated handler **before** adding the five-minute trigger; an older handler would not recognize the email-only branch. On ordinary ASGI hosting, the background loop processes queues every minute. Initial confirmation/support attempts happen after their database transaction commits.

## API and source map

- `backend/email_flows.py`: templates, campaigns, unsubscribe, invitation validation, support form, signed suppression webhook.
- `backend/email_flow_schema.py` and `migrations/versions/0019_email_flows.py`: new tables/backfill.
- `backend/waitlist_email.py`: confirmation payload snapshot, preference link, existing delivery queue.
- `backend/cloudflare_main.py`: private bindings, native Worker transport and email-only cron branch.
- `app/admin/launch/EmailCampaigns.tsx`: preview/confirmation/history inside the existing protected launch page.
- `app/api/admin/launch/emails/`: fixed-path, private Clerk-authenticated proxies.
- `lib/email-public-proxy.ts`: bounded support/invitation/preference forwarding.
- `/support`, `/early-access`, `/waitlist/preferences`: public pages reachable while the public waitlist is enabled.

Admin API endpoints:

```text
GET  /api/admin/launch/emails
POST /api/admin/launch/emails/preview          {kind, limit}
POST /api/admin/launch/emails/{id}/send        {confirm:true}
```

Public endpoints:

```text
POST /api/support                            {email,subject,message,consent:true,website:""}
GET  /api/waitlist/invitation?token=...
POST /api/waitlist/unsubscribe?token=...
POST /api/email/webhook                      signed provider request only, directly on API
```

Support messages are bounded, rate limited and plain text; the form has a honeypot and contact-specific consent. It does not add the sender to the marketing waitlist. The private owner destination is fixed on the server, not supplied by the visitor.

## Validation and operations

The implementation passed 68 frontend tests plus the production build and 81 backend tests, including real isolated PostgreSQL migration/signup integration. Browser review covered desktop/mobile support pages and invalid invitation/preference states. Authenticated admin and valid-token Clerk signup require separate live-session validation; do not substitute an auth bypass.

From `backend`, with an isolated `TEST_DATABASE_URL` and no real sending enabled:

```powershell
$env:RESEND_DELIVERY_ENABLED='false'
.\.venv\Scripts\python.exe -m unittest test_api test_waitlist_email test_launch_settings test_worker_startup test_worker_admin test_email_flows -q
```

The test fixtures explicitly enable fake sending where needed. Production data is never the test database.

Inspect aggregates without exposing recipient addresses or preference tokens:

```sql
SELECT version_num FROM alembic_version;
SELECT status,last_error,COUNT(*) FROM waitlist_email_outbox GROUP BY status,last_error;
SELECT kind,status,last_error,COUNT(*) FROM email_flow_outbox GROUP BY kind,status,last_error;
```

To check actual delivery, correlate a controlled signup's outbox `resend_message_id` with Resend's email event/status. Repeat the signup and confirm no second welcome. Use a provider-documented test recipient for safe diagnostics, then unsubscribe that diagnostic member from later campaigns. Do not send launch announcements to customers during deployment testing.

## Business identity and email footer

Public identity is stored in `platform_business_settings` (migration `0020_business_identity`). Admin → Launch settings → Public business identity configures brand, legal operator, public privacy/support emails, and optional public mailing address. Defaults: Zappa; Aman Sagar; hello@zappa.in; support@zappa.in; blank address. A blank address is shown as pending only in admin and omitted from public pages and emails. No placeholder is sent. `EMAIL_POSTAL_ADDRESS` is superseded by this central setting.

The public `/privacy` page and new email footers use this identity. The dedicated waitlist host remains active, with the earlier mountain design restored. Authenticated admin GET/PATCH `/api/admin/launch/business` requires platform admin authorization; `/api/business-info` returns only the five deliberately public fields.

All three admin campaign kinds remain blocked while the postal address is missing; the dispatcher checks again before sending queued campaigns. Identity changes invalidate stale campaign previews/queued snapshots so an old address is not sent. New transactional waitlist confirmations and support forwarding remain enabled; Clerk authentication emails are unchanged. Existing provider credentials and sender mailboxes are unchanged. No campaign was sent by this release.
