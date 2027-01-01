'use client';

import Link from 'next/link';
import { useState } from 'react';
import { Check, MailMinus } from 'lucide-react';
import { Button } from '@/components/ui/button';
import s from '../../email-pages.module.css';

export default function PreferencesForm({ token }: { token: string }) {
  const [state, setState] = useState<'idle' | 'saving' | 'done'>('idle');
  const [error, setError] = useState('');
  async function unsubscribe() {
    setState('saving'); setError('');
    try {
      const response = await fetch(`/api/waitlist/unsubscribe?token=${encodeURIComponent(token)}`, { method: 'POST' });
      if (!response.ok) throw Error(response.status === 404 || response.status === 422 ? 'This link is invalid or no longer available.' : 'We couldn’t update your preference. Please try again.');
      setState('done');
    } catch (error) { setError(error instanceof Error ? error.message : 'Please try again.'); setState('idle'); }
  }
  return <div className={s.card}><span className={s.successIcon}>{state === 'done' ? <Check size={18} aria-hidden="true" /> : <MailMinus size={18} aria-hidden="true" />}</span><h2>{state === 'done' ? 'You’re unsubscribed.' : 'Leave waitlist updates?'}</h2><p>{state === 'done' ? 'You won’t receive further waitlist invitations, launch announcements or position updates. This does not delete your Zappa account.' : 'Confirm below to stop waitlist invitations, launch announcements and position updates. Opening this page does not change your preference.'}</p>{error && <p className={s.notice} role="alert">{error}</p>}<div className={s.actions}>{state !== 'done' && <Button disabled={state === 'saving'} onClick={() => void unsubscribe()}>{state === 'saving' ? 'Updating…' : 'Unsubscribe from waitlist emails'}</Button>}<Link className={s.textLink} href="/waitlist">Back to Zappa</Link></div>{state === 'done' && <p className={s.privacy} role="status">Your preference has been saved.</p>}</div>;
}
