import type { ReactNode } from 'react';
import Image from 'next/image';
import Link from 'next/link';
import { ShieldCheck, ArrowUpRight, ArrowRight, MousePointer2, ChartNoAxesCombined } from 'lucide-react';
import ZappaWordmark from '@/app/zappa-wordmark';
import ThemeToggle from '@/app/theme-toggle';
import s from './cta-02.module.css';

/* Adapted from Summit Teams by Kedhareswer Naidu (MIT), downloaded with
 * the official 21st CLI. Original source and attribution are retained in
 * /team-management-saas-landing-page/summit-teams-template.
 * Photo is a locally generated original; no external image requests. */
export function SectionCta({ children, badge, countdown }: { children: ReactNode; badge: string; countdown: ReactNode }) {
  return <section className={s.stage} aria-labelledby="waitlist-title">
    <div className={s.hero}>
      <div className={s.heroFrame}>
        <div className={s.heroMedia}><Image src="/images/zappa-alpine-sunset.png" alt="" fill priority sizes="100vw" className={s.heroImage} /></div>
        <div className={s.heroGlow} aria-hidden="true" /><div className={s.heroFade} aria-hidden="true" />
        <header className={s.nav}>
          <Link className={s.brand} href="/" aria-label="Zappa home"><ZappaWordmark /></Link>
          <nav aria-label="Main navigation"><a href="#how-it-works">How it works</a><Link href="/docs#privacy-boundaries">Privacy</Link><Link href="/docs">Documentation</Link></nav>
          <div className={s.navActions}><ThemeToggle iconOnly /><Link className={s.dashboard} href="/dashboard/home">Open dashboard <ArrowUpRight size={14} aria-hidden="true" /></Link></div>
        </header>
        <div className={s.heroCopy}>
          <p className={s.eyebrow}>A clearer view of your website <span className={s.eyebrowTag}><i />{badge}</span></p>
          <h1 id="waitlist-title">Know your audience. Respect their privacy.</h1>
          <p className={s.heroText}>Cookie-free web analytics, made for the things you build. Less noise. More clarity. A better way forward.</p>
          <a className={s.heroCta} href="#join-waitlist">Get early access <span><ArrowRight size={16} aria-hidden="true" /></span></a>
          <p className={s.heroNote}><ShieldCheck size={12} aria-hidden="true" />No cookies. No individual visitor profiles.</p>
        </div>
        <a className={s.scrollCue} href="#how-it-works" aria-label="Explore how Zappa works"><span /></a>
      </div>
    </div>
    <section className={s.how} id="how-it-works" aria-labelledby="how-title">
      <div className={s.howIntro}><p className={s.sectionLabel}>SMALL SCRIPT. CLEARER PICTURE.</p><h2 id="how-title">Built for your next <span>“now I get it.”</span></h2><p>Understand where visits come from and what people find useful, with privacy built in from the start.</p></div>
      <ol className={s.steps}>
        <li><span className={s.stepIcon}><MousePointer2 size={20} strokeWidth={1.5} aria-hidden="true" /></span><div><span className={s.stepNumber}>01 / CONNECT</span><h3>Add your website.</h3><p>Connect your domain and install the lightweight tracking script.</p></div></li>
        <li><span className={s.stepIcon}><ChartNoAxesCombined size={20} strokeWidth={1.5} aria-hidden="true" /></span><div><span className={s.stepNumber}>02 / UNDERSTAND</span><h3>See what’s working.</h3><p>Explore traffic sources, page views and the events that matter to you.</p></div></li>
        <li><span className={s.stepIcon}><ShieldCheck size={20} strokeWidth={1.5} aria-hidden="true" /></span><div><span className={s.stepNumber}>03 / KEEP IT PRIVATE</span><h3>Leave personal profiles out.</h3><p>Get useful aggregate insights without cookies or individual visitor profiles.</p></div></li>
      </ol>
    </section>
    <section className={s.join} id="join-waitlist" aria-labelledby="join-title">
      <div className={s.joinCopy}><p className={s.sectionLabel}>EARLY ACCESS</p><h2 id="join-title">A little less noise. A lot more <em>clarity.</em></h2><p>Be first to hear when Zappa opens. We’ll save you a place on the list.</p><div className={s.countdown}>{countdown}</div></div>
      <div className={s.formPanel}><h3>Join the waitlist</h3><p className={s.formIntro}>For the next thing you’re building.</p>{children}<p className={s.formTrust}><ShieldCheck size={14} aria-hidden="true" />Only occasional updates. Your email stays yours.</p></div>
    </section>
    <footer className={s.footer}><Link href="/" aria-label="Zappa home"><ZappaWordmark /></Link><span>For the things you make.</span><div><Link href="/support">Support</Link><Link href="/docs#privacy-boundaries">Privacy boundaries</Link><Link href="/dashboard/home">Open dashboard <ArrowUpRight size={12} aria-hidden="true" /></Link></div></footer>
  </section>;
}
