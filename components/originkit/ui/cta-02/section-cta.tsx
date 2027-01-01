import type { ReactNode } from 'react';
import Image from 'next/image';
import Link from 'next/link';
import { ArrowUpRight, BarChart3, Globe2, LayoutDashboard, MousePointer2, Radio, Settings2, ShieldCheck } from 'lucide-react';
import ZappaWordmark from '@/app/zappa-wordmark';
import ThemeToggle from '@/app/theme-toggle';
import s from './cta-02.module.css';

export function SectionCta({ children, badge }: { children: ReactNode; badge: string; countdown: ReactNode }) {
  return <section className={s.stage} aria-labelledby="waitlist-title"><div className={s.frame}>
    <header className={s.nav}>
      <Link className={s.navBrand} href="/waitlist" aria-label="Zappa home"><span className={s.glyph}><Image src="/brand/zappa-logo.svg" alt="" width={125} height={32} /></span></Link>
      <nav aria-label="Main navigation"><a href="#product-preview">Product</a><Link href="/docs">Documentation</Link><Link href="/privacy">Privacy</Link></nav>
      <div className={s.navActions}><ThemeToggle iconOnly /><Link className={s.login} href="/sign-in">Log in</Link><a className={s.navJoin} href="#join-waitlist">Join waitlist <ArrowUpRight size={12} aria-hidden="true" /></a></div>
    </header>
    <div className={s.hero}>
      <div className={s.brandTile} aria-label="Zappa"><span className={s.tileGlyph}><Image src="/brand/zappa-logo.svg" alt="" width={156} height={40} priority /></span></div>
      <div className={s.heroCopy}><p className={s.eyebrow}>{badge} <span>·</span> Built for the independent web</p><h1 id="waitlist-title"><span><em>Privacy-first</em> Website</span><span>and Product Analytics</span></h1><p className={s.lead}>Understand your visitors, product journeys and revenue without compromising privacy.</p><div id="join-waitlist" className={s.heroForm}>{children}</div></div>
    </div>
    <section className={s.previewSection} id="product-preview" aria-labelledby="preview-title"><div className={s.previewCaption}><span id="preview-title">Your analytics, in one place.</span><span>Product preview <span className={s.previewDot} /></span></div><div className={s.preview}>
      <aside className={s.previewSidebar}><Link className={s.previewBrand} href="/docs" aria-label="Learn about Zappa"><ZappaWordmark /></Link><span className={s.workspace}><Globe2 size={13} aria-hidden="true" />Your website</span><div className={s.previewMenu}><span className={s.selected}><LayoutDashboard size={13} aria-hidden="true" />Overview</span><span><MousePointer2 size={13} aria-hidden="true" />Events</span><span><Radio size={13} aria-hidden="true" />AI traffic</span><span><Settings2 size={13} aria-hidden="true" />Settings</span></div><p><ShieldCheck size={12} aria-hidden="true" />Privacy comes standard.</p></aside>
      <div className={s.previewMain}><div className={s.previewHeader}><div><p>YOUR WORKSPACE</p><h2>Overview</h2></div><span>Last 30 days</span></div><div className={s.metrics}>{['Visitors','Page views','Events','Bounce rate'].map(label=><div key={label}><span>{label}</span><strong>—</strong></div>)}</div><div className={s.chart}><div><BarChart3 size={19} strokeWidth={1.3} aria-hidden="true" /><h3>A clearer picture starts here.</h3><p>Connect your website to see your analytics.</p></div></div><div className={s.previewBottom}><span>Top pages</span><span>Traffic sources</span><span>Countries</span></div></div>
    </div></section>
    <footer className={s.footer}><span>For the things you make.</span><div><Link href="/support">Support</Link><Link href="/privacy">Privacy</Link><Link href="/dashboard/home">Open dashboard <ArrowUpRight size={12} aria-hidden="true" /></Link></div></footer>
  </div></section>;
}
