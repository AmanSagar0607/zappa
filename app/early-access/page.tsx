import type { Metadata } from 'next';
import Link from 'next/link';
import { SignUp } from '@clerk/nextjs';
import { auth } from '@clerk/nextjs/server';
import { redirect } from 'next/navigation';
import ZappaWordmark from '@/app/zappa-wordmark';
import ThemeToggle from '@/app/theme-toggle';
import { authAppearance } from '@/app/auth-appearance';
import { clerkConfigured } from '@/lib/clerk-config';
import s from '../email-pages.module.css';

export const dynamic = 'force-dynamic';
export const metadata: Metadata = { title: 'Your early access invitation — Zappa', robots: { index: false, follow: false }, referrer: 'no-referrer' };

async function validateInvitation(token: string): Promise<{ email: string } | 'unavailable' | null> {
  if (!/^[a-f0-9]{64}$/i.test(token)) return null;
  const backend = process.env.BACKEND_URL || (!process.env.VERCEL ? 'http://127.0.0.1:8000' : '');
  if (!backend) return 'unavailable';
  try {
    const base = new URL(backend);
    if (base.username || base.password || (process.env.VERCEL && base.protocol !== 'https:')) return 'unavailable';
    const url = new URL('/api/waitlist/invitation', base);
    url.searchParams.set('token', token);
    const response = await fetch(url, { cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(10_000) });
    if (response.status === 404 || response.status === 422 || response.status === 410) return null;
    if (!response.ok) return 'unavailable';
    const data = await response.json();
    return data.valid === true && typeof data.email === 'string' && data.email.length <= 254 ? { email: data.email } : null;
  } catch { return 'unavailable'; }
}

export default async function EarlyAccessPage({ searchParams }: { searchParams: Promise<{ token?: string | string[] }> }) {
  if (clerkConfigured && (await auth()).userId) redirect('/dashboard/home');
  const query = await searchParams;
  const invitation = await validateInvitation(typeof query.token === 'string' ? query.token : '');
  return <main className={s.page}><header className={s.nav}><Link className={s.brand} href="/waitlist" aria-label="Zappa home"><ZappaWordmark /></Link><div className={s.navActions}><ThemeToggle iconOnly /><Link href="/sign-in">Sign in</Link></div></header><section className={s.main} aria-labelledby="invitation-title"><p className={s.eyebrow}>A clearer view starts here</p><h1 id="invitation-title">{invitation && invitation !== 'unavailable' ? 'Your invitation is ready.' : 'Your early access invitation.'}</h1>{invitation === 'unavailable' ? <div className={s.card}><h2>We couldn’t check this invitation.</h2><p>Please refresh in a moment, or contact support if the problem continues.</p><Link className={s.textLink} href="/support">Contact support</Link></div> : !invitation ? <div className={s.card}><h2>This invitation isn’t available.</h2><p>The link may be incomplete or expired. Open the link in your invitation email, or contact the team for help.</p><Link className={s.textLink} href="/support">Contact support</Link></div> : <><p className={s.intro}>Create your Zappa account to start understanding your website. Already have an account? <Link className={s.textLink} href="/sign-in">Sign in</Link>.</p><p className={s.identity}>Invitation for {invitation.email}</p><div className={s.account}>{clerkConfigured ? <SignUp appearance={authAppearance} routing="hash" signInUrl="/sign-in" forceRedirectUrl="/dashboard/home" initialValues={{ emailAddress: invitation.email }} /> : <p className={s.notice} role="status">Account creation is temporarily unavailable. Please contact support.</p>}</div></>}</section></main>;
}
