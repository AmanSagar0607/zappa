'use client';

import Link from 'next/link';
import { useState, type FormEvent } from 'react';
import { ArrowRight, Check } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Spinner } from '@/components/ui/spinner';
import s from '../email-pages.module.css';

export default function SupportForm() {
  const [state, setState] = useState<'idle' | 'sending' | 'success' | 'error'>('idle');
  const [error, setError] = useState('');
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const body = JSON.stringify({ email: data.get('email'), subject: data.get('subject'), message: data.get('message'), consent: data.get('consent') === 'on', website: data.get('website') || '' });
    if (new TextEncoder().encode(body).byteLength > 8192) { setState('error'); setError('Your message is too long. Please shorten it and try again.'); return; }
    setState('sending'); setError('');
    try {
      const response = await fetch('/api/support', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body });
      if (!response.ok) {
        let detail = '';
        try { const result = await response.json(); if (typeof result.detail === 'string') detail = result.detail; } catch { /* Use a readable fallback. */ }
        throw Error(response.status === 429 ? 'Please wait a little before sending another enquiry.' : detail || 'We couldn’t save your enquiry. Please try again.');
      }
      form.reset(); setState('success');
    } catch (error) { setState('error'); setError(error instanceof Error ? error.message : 'Please try again.'); }
  }
  if (state === 'success') return <div className={s.card} role="status"><span className={s.successIcon}><Check size={18} aria-hidden="true" /></span><h2>Your enquiry is saved.</h2><p>Thanks for getting in touch. The Zappa team will reply by email.</p><Link className={s.textLink} href="/waitlist">Back to Zappa</Link></div>;
  const disabled = state === 'sending';
  return <div className={s.card}><form className={s.form} onSubmit={submit}>
    <div className={s.field}><label htmlFor="support-email">Your email</label><Input id="support-email" name="email" type="email" autoComplete="email" placeholder="you@example.com" required maxLength={254} disabled={disabled} /></div>
    <div className={s.field}><label htmlFor="support-subject">Subject</label><Input id="support-subject" name="subject" placeholder="How can we help?" required maxLength={120} disabled={disabled} /></div>
    <div className={s.field}><label htmlFor="support-message">Message</label><textarea id="support-message" name="message" placeholder="Tell us a little about what you need help with." required maxLength={4000} disabled={disabled} /><p className={s.hint}>Please leave out passwords, API keys and private visitor information.</p></div>
    <div className={s.honeypot} aria-hidden="true"><label htmlFor="support-website">Leave this field empty</label><input id="support-website" name="website" tabIndex={-1} autoComplete="off" disabled={disabled} /></div>
    <label className={s.consent}><input name="consent" type="checkbox" required disabled={disabled} />I agree that Zappa may use my email and message to respond to this enquiry.</label>
    {error && <p className={s.notice} role="alert">{error}</p>}
    <div className={s.actions}><Button type="submit" disabled={disabled}>{disabled ? <><Spinner aria-hidden="true" />Sending…</> : <>Send enquiry <ArrowRight size={15} aria-hidden="true" /></>}</Button><Link className={s.textLink} href="/waitlist">Back to Zappa</Link></div>
  </form><p className={s.privacy}>This enquiry does not subscribe you to marketing emails. <Link href="/docs#privacy-boundaries">Privacy boundaries</Link></p></div>;
}
