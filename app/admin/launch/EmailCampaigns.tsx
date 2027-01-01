'use client';

import { useCallback, useEffect, useState } from 'react';
import { ArrowRight, Check, Mail, RefreshCw } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow, TableEmptyRow } from '@/components/ui/table';
import s from '../admin.module.css';
import e from './emails.module.css';

type Kind = 'early_access' | 'launch' | 'position_update';
type Campaign = { id: string; kind: Kind; status: string; recipient_count: number; sent: number; failed: number; created_at: string };
type Configuration = {
  configured: boolean; senders: Record<Kind | 'support', string>; support_inbox_configured: boolean;
  postal_address_configured: boolean; waitlist_enabled: boolean;
  counts: { total: number; subscribed: number; invited: number }; campaigns: Campaign[];
};
type Preview = { id: string; kind: Kind; recipient_count: number; from: string; subject: string; text: string; recipients: string[]; expires_at: string };
const labels: Record<Kind, string> = { early_access: 'Early access invitation', launch: 'Product launch announcement', position_update: 'Waitlist position update' };
const descriptions: Record<Kind, string> = {
  early_access: 'Invite a batch of subscribed people from the waitlist to create their Zappa account.',
  launch: 'Announce that Zappa is open. Public waitlist mode must be disabled before sending.',
  position_update: 'Send a current position update calculated from the recorded waitlist, without making promises about access dates.',
};

async function readResponse<T>(response: Response): Promise<T> {
  let data: { detail?: unknown } & T;
  try { data = await response.json(); } catch { throw Error('The email service returned an unexpected response. Please try again.'); }
  if (!response.ok) throw Error(typeof data.detail === 'string' ? data.detail : `Email request failed (${response.status}).`);
  return data;
}

export default function EmailCampaigns({ waitlistEnabled }: { waitlistEnabled: boolean | null }) {
  const [configuration, setConfiguration] = useState<Configuration | null>(null);
  const [kind, setKind] = useState<Kind>('early_access');
  const [limit, setLimit] = useState('25');
  const [preview, setPreview] = useState<Preview | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState<'loading' | 'preview' | 'send' | ''>('loading');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [expired, setExpired] = useState(false);

  const load = useCallback(async (signal?: AbortSignal) => {
    const data = await readResponse<Configuration>(await fetch('/api/admin/launch/emails', { cache: 'no-store', signal }));
    if (!signal?.aborted) setConfiguration(data);
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal).catch(error => { if (!controller.signal.aborted) setError(error.message); }).finally(() => { if (!controller.signal.aborted) setBusy(''); });
    return () => controller.abort();
  }, [load]);
  useEffect(() => {
    if (!preview) { setExpired(false); return; }
    const remaining = new Date(preview.expires_at).getTime() - Date.now();
    setExpired(remaining <= 0);
    const timer = window.setTimeout(() => setExpired(true), Math.max(0, Math.min(remaining, 2_147_483_647)));
    return () => window.clearTimeout(timer);
  }, [preview]);

  function resetPreview() { setPreview(null); setConfirmed(false); setNotice(''); setError(''); }
  async function createPreview() {
    const size = Number(limit);
    if (!Number.isInteger(size) || size < 1 || size > 100) { setError('Choose a batch size between 1 and 100.'); return; }
    setBusy('preview'); setError(''); setNotice(''); setPreview(null); setConfirmed(false);
    try {
      setPreview(await readResponse<Preview>(await fetch('/api/admin/launch/emails/preview', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ kind, limit: size }) })));
    } catch (error) { setError(error instanceof Error ? error.message : 'Could not prepare the preview.'); }
    finally { setBusy(''); }
  }
  async function sendPreview() {
    if (!preview || !confirmed || expired) return;
    setBusy('send'); setError(''); setNotice('');
    try {
      const result = await readResponse<{ queued: number }>(await fetch(`/api/admin/launch/emails/${encodeURIComponent(preview.id)}/send`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ confirm: true }) }));
      setNotice(`${result.queued.toLocaleString()} email${result.queued === 1 ? '' : 's'} queued. Check delivery progress below; queued does not mean delivered.`);
      setPreview(null); setConfirmed(false); await load();
    } catch (error) { setError(error instanceof Error ? error.message : 'Could not queue this campaign.'); }
    finally { setBusy(''); }
  }
  async function refresh() {
    setBusy('loading'); setError('');
    try { await load(); } catch (error) { setError(error instanceof Error ? error.message : 'Could not refresh email status.'); } finally { setBusy(''); }
  }
  const publicWaitlistEnabled = waitlistEnabled ?? configuration?.waitlist_enabled;
  const launchBlocked = preview?.kind === 'launch' && publicWaitlistEnabled;
  const canSend = !!preview && !!configuration?.configured && !!configuration.postal_address_configured && confirmed && !expired && !launchBlocked && preview.recipient_count > 0 && !busy;

  return <section className={s.panel} aria-labelledby="email-management-title">
    <div className={s.sectionHead}><div><h2 id="email-management-title">Waitlist emails</h2><p>Prepare a batch, review its recipients, then choose when to send.</p></div><Mail size={18} aria-hidden="true" /></div>
    {error && <p className={s.notice} role="alert">{error}</p>}
    {notice && <p className={s.notice} role="status"><Check size={16} aria-hidden="true" />{notice}</p>}
    {!configuration ? <div className={e.loading}><p>{busy ? 'Loading email settings…' : 'Email settings could not be loaded.'}</p>{!busy && <Button variant="outline" onClick={() => void refresh()}>Try again</Button>}</div> : <>
      <dl className={e.overview}><div><dt>On the list</dt><dd>{configuration.counts.total.toLocaleString()}</dd></div><div><dt>Subscribed</dt><dd>{configuration.counts.subscribed.toLocaleString()}</dd></div><div><dt>Invited</dt><dd>{configuration.counts.invited.toLocaleString()}</dd></div><div><dt>Sending</dt><dd className={e.textValue}>{configuration.configured ? 'Configured' : 'Setup needed'}</dd></div></dl>
      {!configuration.configured && <p className={s.notice} role="status">Sending is unavailable until the backend email credential and sender are configured. You can still review a draft.</p>}
      <div className={e.composer}>
        <div className={e.fields}>
          <label htmlFor="email-kind">Email event<select id="email-kind" value={kind} disabled={!!busy} onChange={event => { setKind(event.target.value as Kind); resetPreview(); }}><option value="early_access">Early access invitation</option><option value="launch">Product launch announcement</option><option value="position_update">Waitlist position update</option></select></label>
          <label htmlFor="email-limit">Maximum recipients<input id="email-limit" type="number" min="1" max="100" step="1" value={limit} disabled={!!busy} onChange={event => { setLimit(event.target.value); resetPreview(); }} /></label>
        </div>
        <p className={e.description}>{descriptions[kind]}</p>
        <p className={e.sender}>From <strong>{configuration.senders[kind]}</strong></p>
        {kind === 'launch' && publicWaitlistEnabled && <p className={e.constraint}>Open public access above before sending a launch announcement.</p>}
        {!configuration.postal_address_configured && <p className={e.constraint}>Marketing campaigns are blocked until a complete public mailing address is saved in Business identity above. Transactional waitlist confirmations and support emails remain enabled when sending is configured.</p>}
        <Button variant="outline" disabled={!!busy} onClick={() => void createPreview()}>{busy === 'preview' ? 'Preparing preview…' : 'Preview email and recipients'}<ArrowRight size={14} aria-hidden="true" /></Button>
      </div>
      {preview && <section className={e.preview} aria-labelledby="email-preview-title">
        <div className={e.previewHead}><div><p className={e.eyebrow}>REVIEW BEFORE SENDING</p><h3 id="email-preview-title">{labels[preview.kind]}</h3></div><span>{preview.recipient_count.toLocaleString()} recipient{preview.recipient_count === 1 ? '' : 's'}</span></div>
        <dl className={e.envelope}><div><dt>From</dt><dd>{preview.from}</dd></div><div><dt>Subject</dt><dd>{preview.subject}</dd></div></dl>
        <p className={e.expiry}>Example for {preview.recipients[0] || 'the first recipient'}. Links and waitlist details are personalized for each recipient.</p>
        <pre className={e.emailText}>{preview.text}</pre>
        <details className={e.recipients}><summary>Review recipient addresses ({preview.recipient_count})</summary>{preview.recipients.length ? <ul>{preview.recipients.map(email => <li key={email}>{email}</li>)}</ul> : <p>No eligible recipients for this batch.</p>}</details>
        <p className={e.expiry}>{expired ? 'This preview expired. Prepare a new preview to send.' : `Preview expires ${new Date(preview.expires_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}.`}</p>
        <label className={e.confirm}><input type="checkbox" checked={confirmed} disabled={!!busy || expired || !preview.recipient_count} onChange={event => setConfirmed(event.target.checked)} />I reviewed the message and recipient list and want to send this batch.</label>
        <Button disabled={!canSend} onClick={() => void sendPreview()}>{busy === 'send' ? 'Queuing emails…' : `Send to ${preview.recipient_count} recipient${preview.recipient_count === 1 ? '' : 's'}`}</Button>
      </section>}
      <div className={`${s.sectionHead} ${e.historyHead}`}><div><h2>Email history</h2><p>Sent counts mean accepted by the email provider.</p></div><Button variant="outline" size="sm" disabled={!!busy} onClick={() => void refresh()}><RefreshCw size={13} aria-hidden="true" />Refresh status</Button></div>
      <Table aria-label="Email campaign history"><TableHeader><TableRow><TableHead>Event</TableHead><TableHead>Status</TableHead><TableHead className={s.numeric}>Recipients</TableHead><TableHead className={s.numeric}>Sent</TableHead><TableHead className={s.numeric}>Failed</TableHead></TableRow></TableHeader><TableBody>{configuration.campaigns.length ? configuration.campaigns.map(campaign => <TableRow key={campaign.id}><TableCell><span className={s.projectName}>{labels[campaign.kind] || campaign.kind}</span><span className={s.secondary}>{new Date(campaign.created_at).toLocaleString('en-US', { timeZone: 'UTC' })} UTC</span></TableCell><TableCell><span className={e.status}>{campaign.status.replaceAll('_', ' ')}</span></TableCell><TableCell className={s.numeric}>{campaign.recipient_count}</TableCell><TableCell className={s.numeric}>{campaign.sent}</TableCell><TableCell className={s.numeric}>{campaign.failed}</TableCell></TableRow>) : <TableEmptyRow colSpan={5}>No campaigns yet. Creating a preview does not send email.</TableEmptyRow>}</TableBody></Table>
      <p className={s.footnote}>Support enquiries use {configuration.senders.support}. Support form routing is {configuration.support_inbox_configured ? 'configured' : 'not configured'}. Campaigns only include eligible subscribed addresses; unsubscribed people are excluded.</p>
    </>}
  </section>;
}
