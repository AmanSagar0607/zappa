'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import { ArrowLeft, ArrowUpRight, Check, Code2, Copy, LayoutPanelTop, Radio } from 'lucide-react';
import InsightsCard from './InsightsCard';
import s from './share.module.css';

export default function ShareBuilder({ projectId }: { projectId: string }) {
  const [format, setFormat] = useState('card');
  const [theme, setTheme] = useState<'light' | 'dark'>('light');
  const [days, setDays] = useState(7);
  const [token, setToken] = useState('');
  const [origin, setOrigin] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [copied, setCopied] = useState('');
  const [installMode, setInstallMode] = useState<'embed' | 'api'>('embed');
  useEffect(() => { setOrigin(window.location.origin); }, []);
  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(''), 2000);
    return () => clearTimeout(timer);
  }, [copied]);
  const params = new URLSearchParams({ ...(token ? { token } : { demo: '1' }), days: String(days), theme, format });
  const url = `${origin}/embed/insights?${params}`;
  const snippet = `<iframe\n  src="${url.replaceAll('&', '&amp;')}"\n  title="Website traffic insights"\n  width="${format === 'button' ? '360' : '480'}" height="${format === 'button' ? '240' : '560'}"\n  style="border:0;max-width:100%;border-radius:16px"\n  loading="lazy" referrerpolicy="no-referrer"\n></iframe>`;
  const apiUrl = `${origin}/api/public/insights?${new URLSearchParams({ token: token || 'YOUR_PUBLIC_SHARE_TOKEN', days: String(days) })}`;
  const apiSnippet = `// Public analytics for this project. No login or private API key required.\nconst response = await fetch(${JSON.stringify(apiUrl)}, {\n  credentials: 'omit',\n  cache: 'no-store',\n});\nif (!response.ok) throw new Error('Analytics unavailable');\nconst { metrics, previous, series } = await response.json();\n\n// Build your own card, chart, counter, or page.\nconsole.log(metrics.visitors, metrics.pageviews);\n// series: [{ date: 'YYYY-MM-DD', visitors: number, pageviews: number }]\n// previous: totals for the preceding ${days} days.\n// To keep a custom UI live, refetch every 30 seconds while visible.`;
  const aiPrompt = installMode === 'api'
    ? `Add a public analytics section to my website using this project's Zappa public API. Build a custom card or chart that matches my existing website design. Fetch this URL: ${apiUrl}${token ? '' : ' (replace YOUR_PUBLIC_SHARE_TOKEN after I create my public analytics link)'}. This is an intentionally public, read-only analytics link; do not request or expose my private Zappa API keys or tracker write key. Browser fetch is supported across origins with credentials omitted. The JSON contains metrics and previous (each with visitors and pageviews), plus series (daily UTC date, visitors, pageviews). Show real values only, with loading, empty and error states. Refresh every 30 seconds while the page is visible, stop timers on unmount, and handle expired links and rate limits. Use responsive layout and accessible labels.\n\n${apiSnippet}`
    : `Add this Zappa ${format === 'button' ? 'compact analytics badge' : 'interactive insights card'} to my website. Place it in a suitable section using the existing site layout, and make it responsive on mobile. Use the exact iframe below${token ? '' : ' (this is a sample-data preview; I will replace it with my live embed later)'}. In React or JSX, convert HTML attribute names to their React equivalents and use a style object. Preserve the iframe URL and query parameters; decode HTML &amp; entities to & in JSX. Keep its height so the card is not clipped, retain the accessible title and referrer policy, and do not recreate the chart or hardcode its numbers. The iframe handles its own chart interactions${token ? ' and refreshes live totals every 30 seconds' : ''}.\n\n${snippet}`;
  async function publish() {
    setBusy(true); setMessage('');
    try {
      const response = await fetch(`/api/projects/${encodeURIComponent(projectId)}/share-card`, { method: 'POST' });
      if (response.redirected || !response.headers.get('content-type')?.includes('application/json')) throw new Error('Sign in to your project to create a share link.');
      const result = await response.json();
      if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Sign in to your project to create a share link.');
      setToken(result.token); setMessage('Live share link created. It expires in 30 days.');
    } catch (error) { setMessage(error instanceof Error ? error.message : 'Could not create a share link.'); }
    finally { setBusy(false); }
  }
  async function copy(value: string, kind: string) {
    try { await navigator.clipboard.writeText(value); setCopied(kind); }
    catch { setMessage('Clipboard unavailable. Select and copy the code below.'); }
  }
  return <main className={s.page}>
    <nav className={s.nav}><Link className={s.wordmark} href="/">Zappa.</Link><Link href={projectId ? `/dashboard/home?projectId=${encodeURIComponent(projectId)}` : '/dashboard/home'}><ArrowLeft size={14} /> Back to dashboard</Link></nav>
    <div className={s.intro}><span className={s.eyebrow}>A LITTLE WINDOW INTO YOUR GROWTH</span><h1>Your insights.<br /><em>Out in the open.</em></h1><p>Give your numbers a home on your website.<br />One small card. Always up to date.</p></div>
    <div className={s.workspace}>
      <section className={s.settings} aria-labelledby="customize-title"><div className={s.sectionTitle}><span>01</span><h2 id="customize-title">Make it yours</h2></div>
        <fieldset><legend>Format</legend><div className={s.formatOptions}>{[['card', 'Insights card', 'The full picture'], ['button', 'Compact badge', 'Just the essentials']].map(([value, label, caption]) => <button key={value} type="button" aria-pressed={format === value} onClick={() => setFormat(value)}>{value === 'card' ? <LayoutPanelTop size={19} /> : <Radio size={19} />}<strong>{label}</strong><small>{caption}</small>{format === value && <Check className={s.selectionCheck} size={13} />}</button>)}</div></fieldset>
        <fieldset><legend>Appearance</legend><div className={s.segmented}>{(['light', 'dark'] as const).map(value => <button key={value} type="button" aria-pressed={theme === value} onClick={() => setTheme(value)}>{value === 'light' ? 'Light' : 'Dark'}</button>)}</div></fieldset>
        <fieldset><legend>Reporting period <span>Rolling · UTC</span></legend><div className={s.segmented}>{[7, 30, 90].map(value => <button key={value} type="button" aria-pressed={days === value} onClick={() => setDays(value)}>{value} days</button>)}</div></fieldset>
        <div className={s.note}><Radio size={16} /><p>Live cards refresh every 30 seconds. Hover to explore the chart, or click a legend to focus on a metric.</p></div>
        <div className={s.publish}><h3>Ready to share?</h3><p>Publish only visitor and view totals. Anyone with your link can see them for 30 days.</p>{projectId ? <button className={s.primary} disabled={busy || !!token} onClick={publish}>{busy ? 'Creating link…' : token ? 'Live sharing enabled' : 'Create live share link'}<ArrowUpRight size={15} /></button> : <Link className={s.primary} href="/dashboard/home">Choose a project to share <ArrowUpRight size={15} /></Link>}</div>
      </section>
      <section className={s.previewSection} aria-labelledby="preview-title"><div className={s.previewHeader}><h2 id="preview-title">LIVE PREVIEW</h2><span><i />{token ? 'Connected to your project' : 'Sample data'}</span></div><div className={s.previewCanvas}><div className={s.cardWrap} data-compact={format === 'button' || undefined}><InsightsCard token={token} theme={theme} days={days} compact={format === 'button'} demo={!token} /></div></div><p className={s.previewCaption}>{token ? 'Your actual traffic, refreshed automatically.' : 'Preview uses illustrative data. Create a live link to connect your traffic.'}</p></section>
      <section className={s.codeSection} aria-labelledby="embed-title"><div className={s.codeHeading}><div className={s.sectionTitle}><span>02</span><h2 id="embed-title">Use your analytics anywhere</h2></div><span className={s.codeTag}><Code2 size={14} />{installMode === 'api' ? 'JavaScript' : 'HTML'}</span></div>
        <div className={`${s.segmented} ${s.installModes}`} role="group" aria-label="Integration method"><button type="button" aria-pressed={installMode === 'embed'} onClick={() => setInstallMode('embed')}>Embed a card</button><button type="button" aria-pressed={installMode === 'api'} onClick={() => setInstallMode('api')}>Public API · build your own</button></div>
        <p>{installMode === 'api' ? 'Use your project’s public visitor and view totals independently. Build your own card, chart, counter, or website section.' : 'Paste this snippet wherever you want your insights to appear.'}</p>
        {installMode === 'api' && <div className={s.apiEndpoint}><label htmlFor="public-analytics-url">Public analytics URL</label><div><input id="public-analytics-url" readOnly value={apiUrl} onFocus={event => event.currentTarget.select()} /><button type="button" disabled={!token} onClick={() => copy(apiUrl, 'api-url')}>{copied === 'api-url' ? 'Copied' : 'Copy API URL'}</button></div><p>{token ? 'Read-only JSON · works on any website · no login required' : 'Create a live share link above to get a working API URL for this project.'}</p></div>}
        <div className={s.codeBox}><pre tabIndex={0}><code>{installMode === 'api' ? apiSnippet : snippet}</code></pre><button type="button" aria-label={installMode === 'api' ? 'Copy JavaScript example' : 'Copy iframe code'} onClick={() => copy(installMode === 'api' ? apiSnippet : snippet, 'code')}>{copied === 'code' ? <Check size={15} /> : <Copy size={15} />}{copied === 'code' ? 'Copied' : installMode === 'api' ? 'Copy JavaScript' : token ? 'Copy embed' : 'Copy demo embed'}</button></div><div className={s.codeFooter}><span>{token ? 'Public links expire after 30 days. Generate a new one to renew.' : installMode === 'api' ? 'Replace YOUR_PUBLIC_SHARE_TOKEN with a generated public share token.' : 'This snippet shows sample data until you create a live share link.'}</span>{installMode === 'embed' && <button type="button" onClick={() => copy(url, 'link')}>{copied === 'link' ? 'Link copied' : 'Copy direct link'} <ArrowUpRight size={13} /></button>}</div>
        <div className={s.aiInstall}><div><h3>Add with AI</h3><p>Building your website with AI? Give your website builder or coding assistant a ready-to-use prompt.</p></div><button type="button" onClick={() => copy(aiPrompt, 'prompt')}>{copied === 'prompt' ? <Check size={14} /> : <Copy size={14} />}{copied === 'prompt' ? 'Prompt copied' : 'Copy AI prompt'}</button><details><summary>Preview prompt</summary><textarea aria-label="Website builder AI prompt" readOnly value={aiPrompt} rows={7} onFocus={event => event.currentTarget.select()} /></details></div>
        <p className={s.message} role="status">{message || (copied === 'prompt' ? 'AI prompt copied. Paste it into your website builder or coding assistant.' : '')}</p></section>
    </div><footer className={s.footer}>Small card. Real numbers. <span>Made with Zappa.</span></footer>
  </main>;
}
