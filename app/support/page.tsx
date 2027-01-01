import type { Metadata } from 'next';
import Link from 'next/link';
import ZappaWordmark from '@/app/zappa-wordmark';
import ThemeToggle from '@/app/theme-toggle';
import SupportForm from './SupportForm';
import s from '../email-pages.module.css';

export const metadata: Metadata = { title: 'Contact support — Zappa', description: 'Get help with your Zappa analytics workspace.' };
export default function SupportPage() {
  return <main className={s.page}><header className={s.nav}><Link className={s.brand} href="/waitlist" aria-label="Zappa home"><ZappaWordmark /></Link><div className={s.navActions}><ThemeToggle iconOnly /><Link href="/sign-in">Sign in</Link></div></header><section className={s.main} aria-labelledby="support-title"><p className={s.eyebrow}>A little help, from Zappa</p><h1 id="support-title">Let’s work it out.</h1><p className={s.intro}>A question, an unexpected result, or something you’d like to see in Zappa? Send the team a message.</p><SupportForm /></section><footer className={s.footer}><span>For the things you make.</span><Link href="/docs#privacy-boundaries">Privacy boundaries</Link></footer></main>;
}
