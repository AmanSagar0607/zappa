import type { Metadata } from 'next';
import Link from 'next/link';
import ZappaWordmark from '@/app/zappa-wordmark';
import ThemeToggle from '@/app/theme-toggle';
import PreferencesForm from './PreferencesForm';
import s from '../../email-pages.module.css';

export const metadata: Metadata = { title: 'Email preferences — Zappa', robots: { index: false, follow: false }, referrer: 'no-referrer' };
export default async function PreferencesPage({ searchParams }: { searchParams: Promise<{ token?: string | string[] }> }) {
  const query = await searchParams;
  const token = typeof query.token === 'string' && /^[a-f0-9]{64}$/i.test(query.token) ? query.token : '';
  return <main className={s.page}><header className={s.nav}><Link className={s.brand} href="/waitlist" aria-label="Zappa home"><ZappaWordmark /></Link><ThemeToggle iconOnly /></header><section className={s.main} aria-labelledby="preferences-title"><p className={s.eyebrow}>Your inbox, your choice</p><h1 id="preferences-title">Email preferences.</h1><p className={s.intro}>Manage the waitlist updates you receive from Zappa.</p>{token ? <PreferencesForm token={token} /> : <div className={s.card}><h2>This link isn’t complete.</h2><p>Open the unsubscribe link from a Zappa waitlist email to update your preference.</p><Link className={s.textLink} href="/support">Contact support</Link></div>}</section></main>;
}
