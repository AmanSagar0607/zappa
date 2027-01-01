import type { Metadata } from 'next';
import Link from 'next/link';
import ZappaWordmark from '@/app/zappa-wordmark';
import ThemeToggle from '@/app/theme-toggle';
import { getBusinessInfo } from '@/lib/business-info';
import s from '../email-pages.module.css';
import p from './privacy.module.css';

export const dynamic = 'force-dynamic';
export const metadata: Metadata = { title: 'Privacy Policy — Zappa', description: 'How Zappa handles account details, waitlist emails and website analytics.' };

export default async function PrivacyPage() {
  const business = await getBusinessInfo();
  return <main className={s.page}>
    <header className={s.nav}><Link className={s.brand} href="/waitlist" aria-label="Zappa home"><ZappaWordmark /></Link><div className={s.navActions}><ThemeToggle iconOnly /><Link href="/support">Contact support</Link></div></header>
    <article className={`${s.main} ${p.article}`} aria-labelledby="privacy-title">
      <p className={s.eyebrow}>Privacy Policy</p><h1 id="privacy-title">Useful insights. Clear boundaries.</h1>
      <p className={s.intro}>{business.brand_name} is independently developed and operated by {business.legal_operator}. This page explains how we handle information when you join our waitlist, create an account or use our analytics service.</p>
      <section><h2>Waitlist and email</h2><p>We record your email address and consent when you join the waitlist. We use them to confirm your place, share early access invitations and send updates you have agreed to receive. Marketing emails include an unsubscribe link. Our emails do not use open tracking pixels.</p></section>
      <section><h2>Your account and projects</h2><p>Clerk provides account authentication. We process account details such as your name, email, sign-in information and service activity to provide and protect your account. We also store project configuration, including domains, verification settings, event definitions and retention preferences.</p></section>
      <section><h2>Website analytics</h2><p>Connected websites send page views and configured events. Analytics may include page paths, referrers, browser and device information, approximate geography and crawler observations. Network information may be processed to receive requests, derive approximate location and protect the service. Reports focus on aggregate activity; we do not build advertising profiles of individual visitors.</p><p>Website owners choose what events to send and are responsible for their own disclosures and configuration. Avoid sending names, email addresses or other personal information in event properties or page URLs.</p></section>
      <section><h2>Cookies and essential storage</h2><p>The website analytics tracker is cookie-free. Signing in to the Zappa application uses essential authentication cookies or storage, and the application may remember preferences such as your theme. Cookie-free analytics does not mean that no information is processed.</p></section>
      <section><h2>Service providers and security</h2><p>We use infrastructure and service providers including Vercel, Cloudflare, Neon, Clerk and Resend to host the application, process requests, store information, authenticate accounts and deliver email. Providers receive information needed for those services. We use access controls and other safeguards to protect information, but no system can guarantee complete security.</p></section>
      <section><h2>Retention and your choices</h2><p>Analytics retention is configurable for each project. Account, configuration and communication records are retained as needed to operate the service, respond to enquiries and meet applicable obligations. You can unsubscribe from marketing emails using their unsubscribe link. Contact us to request access, correction or deletion of your information, or to ask about retention.</p></section>
      <section><h2>Contact</h2><p>For privacy requests, email <a href={`mailto:${business.privacy_email}`}>{business.privacy_email}</a>. For help using {business.brand_name}, email <a href={`mailto:${business.support_email}`}>{business.support_email}</a>.</p>{business.postal_address.trim() && <address className={p.address}>{business.legal_operator}<br />{business.postal_address}</address>}</section>
    </article>
    <footer className={s.footer}><span>For the things you make.</span><Link href="/waitlist">Back to {business.brand_name}</Link></footer>
  </main>;
}
