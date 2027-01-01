'use client';
import { Spinner } from '@/components/ui/spinner';

import { useState, type FormEvent } from 'react';
import { ArrowRight, MailCheck } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Field, FieldDescription, FieldGroup, FieldLabel } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import s from './waitlist.module.css';

type FormState = 'idle' | 'submitting' | 'success' | 'error';

export default function WaitlistForm() {
  const [state, setState] = useState<FormState>('idle');
  const [message, setMessage] = useState('');
  const [alreadyRegistered, setAlreadyRegistered] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    setState('submitting');
    setMessage('');

    const formData = new FormData(event.currentTarget);
    try {
      const response = await fetch('/api/waitlist', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: formData.get('email'), consent: formData.get('consent') === 'on' }),
      });
      if (!response.ok) throw new Error(response.status === 429 ? 'Please wait a moment before trying again.' : 'We couldn’t add you just now. Please try again.');
      const result: { accepted?: boolean; already_registered?: boolean } = await response.json();
      setAlreadyRegistered(result.already_registered === true);
      setState('success');
      form.reset();
    } catch (error) {
      setState('error');
      setMessage(error instanceof Error ? error.message : 'Something went wrong. Please try again.');
    }
  }

  if (state === 'success') {
    return (
      <div className={s.success} role="status" aria-live="polite" aria-atomic="true">
        <span className={s.successIcon}><MailCheck strokeWidth={1.5} aria-hidden="true" /></span>
        <div className={s.successCopy}>
          <h4>{alreadyRegistered ? 'You’re already in the queue.' : 'You’re on the list.'}</h4>
          <p>{alreadyRegistered ? 'Check your inbox for your Zappa confirmation. Your place is saved—there’s no need to join again.' : 'Check your inbox for your confirmation. We’ll email you when early access opens.'}</p>
        </div>
      </div>
    );
  }

  return (
    <form className={s.form} onSubmit={handleSubmit}>
      <FieldGroup className={s.fieldGroup}>
        <Field>
          <FieldLabel className={s.fieldLabel} htmlFor="waitlist-email">Email address</FieldLabel>
          <div className={s.inputRow}>
            <Input className={s.emailInput} id="waitlist-email" name="email" type="email" autoComplete="email" placeholder="you@example.com" required maxLength={254} disabled={state === 'submitting'} />
            <Button className={s.submit} type="submit" disabled={state === 'submitting'}>
              {state === 'submitting' ? <Spinner className={s.spinner} aria-hidden="true" /> : <>Join waitlist <ArrowRight data-icon="inline-end" aria-hidden="true" /></>}
            </Button>
          </div>
        </Field>
        <Field orientation="horizontal" className={s.consentField}>
          <input className={s.checkbox} id="waitlist-consent" name="consent" type="checkbox" required disabled={state === 'submitting'} />
          <div className={s.consentCopy}>
            <FieldLabel htmlFor="waitlist-consent">Email me occasional early-access updates.</FieldLabel>
            <FieldDescription className={s.consentDescription}>We use your email only for Zappa updates. No tracking pixels or list sharing.</FieldDescription>
          </div>
        </Field>
      </FieldGroup>
      <p className={`${s.message} ${state === 'error' ? s.error : ''}`} role="status" aria-live="polite">{message}</p>
    </form>
  );
}
