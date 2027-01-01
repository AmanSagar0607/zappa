'use client';

import { useEffect, useState, type FormEvent } from 'react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import type { BusinessInfo } from '@/lib/business-info';
import s from '../admin.module.css';
import b from './business.module.css';

export default function BusinessIdentity({ onSaved }: { onSaved?: () => void }) {
  const [value, setValue] = useState<BusinessInfo | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    fetch('/api/admin/launch/business', { cache: 'no-store', signal: controller.signal }).then(async response => {
      if (!response.ok) throw Error('Cannot load business identity.');
      return response.json();
    }).then(setValue).catch(error => { if (!controller.signal.aborted) setError(error.message); });
    return () => controller.abort();
  }, []);
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!value) return;
    setBusy(true); setError(''); setNotice('');
    try {
      const response = await fetch('/api/admin/launch/business', { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(value) });
      const result = await response.json();
      if (!response.ok) throw Error(typeof result.detail === 'string' ? result.detail : 'Cannot save business identity. Check the public details and mailing address.');
      setValue(result); setNotice('Public business details saved.'); onSaved?.();
    } catch (error) { setError(error instanceof Error ? error.message : 'Cannot save business identity.'); }
    finally { setBusy(false); }
  }
  function change(key: keyof BusinessInfo, next: string) { setValue(current => current ? { ...current, [key]: next } : current); setNotice(''); }
  return <section className={s.panel} aria-labelledby="business-title"><h2 id="business-title">Public business identity</h2><p className={s.footnote}>These details appear on the privacy page and in email footers. Use public contact addresses; keep private inboxes out of these fields.</p>
    {error && <p className={s.notice} role="alert">{error}</p>}
    {!value ? <p className={s.footnote}>{error ? 'Reload the page to try again.' : 'Loading business details…'}</p> : <form className={b.form} onSubmit={event => void save(event)}>
      <div className={b.grid}><label>Brand name<Input required maxLength={100} value={value.brand_name} disabled={busy} onChange={event => change('brand_name', event.target.value)} /></label><label>Legal operator<Input required maxLength={200} value={value.legal_operator} disabled={busy} onChange={event => change('legal_operator', event.target.value)} /></label><label>Privacy email<Input type="email" required maxLength={254} value={value.privacy_email} disabled={busy} onChange={event => change('privacy_email', event.target.value)} /></label><label>Support email<Input type="email" required maxLength={254} value={value.support_email} disabled={busy} onChange={event => change('support_email', event.target.value)} /></label></div>
      <label className={b.address}>Public mailing address<textarea maxLength={1000} rows={3} value={value.postal_address} disabled={busy} onChange={event => change('postal_address', event.target.value)} aria-describedby="address-help" /></label>
      <p className={b.hint} id="address-help">Leave blank while the address is pending. Nothing is published for a blank address. Enter a real, complete mailing address when ready; placeholder addresses are not accepted.</p>
      {!value.postal_address.trim() && <p className={b.status}>Mailing address pending. Marketing campaigns are blocked. Waitlist confirmations and support emails remain enabled when email sending is configured.</p>}
      <div className={b.actions}><Button type="submit" disabled={busy}>{busy ? 'Saving…' : 'Save business details'}</Button><p role="status" className={b.hint}>{notice}</p></div>
    </form>}
  </section>;
}
