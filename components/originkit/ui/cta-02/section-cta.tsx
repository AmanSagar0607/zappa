import type { ReactNode } from 'react';
import Link from 'next/link';
import { ShieldCheck, ArrowUpRight } from 'lucide-react';
import ZappaWordmark from '@/app/zappa-wordmark';
import ThemeToggle from '@/app/theme-toggle';
import s from './cta-02.module.css';

export function SectionCta({ children, badge, countdown }: { children: ReactNode; badge: string; countdown: ReactNode }) {
  return <section className={s.stage} aria-labelledby="waitlist-title">
    <header className={s.nav}><Link href="/" aria-label="Zappa home"><ZappaWordmark /></Link><div><ThemeToggle iconOnly /><Link href="/dashboard/home">Open dashboard <ArrowUpRight size={15} aria-hidden="true" /></Link></div></header>
    <div className={s.body}>
      <div className={s.copy}>
        <p className={s.badge} data-keep-out="box"><span />{badge}</p>
        <h1 id="waitlist-title" data-keep-out="lines">A clearer view.<br /><span>Get <em>early access.</em></span></h1>
        <p className={s.lead} data-keep-out="lines">Good things start small. Join the Zappa waitlist for<br className={s.lineBreak} /> privacy-conscious analytics built for the independent web.</p>
        <div className={s.formPanel} data-keep-out="box">{children}</div>
        <p className={s.trust} data-keep-out="box"><ShieldCheck size={15} aria-hidden="true" />Only occasional updates. Your email stays yours.</p>
        <div className={s.countdown} data-keep-out="box">{countdown}</div>
      </div>
    </div>
    <footer className={s.footer}><span>For the things you make.</span><Link href="/docs#privacy-boundaries">Privacy boundaries</Link><Link href="/">Back to Zappa <ArrowUpRight size={12} aria-hidden="true" /></Link></footer>
  </section>;
}
