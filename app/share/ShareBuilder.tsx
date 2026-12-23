'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import { ArrowLeft, ArrowUpRight, Check, Code2, Copy, Globe, Lock, Radio, Share2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import InsightsCard from './InsightsCard';
import dashboard from '../dashboard/dashboard.module.css';
import s from './share.module.css';

type Permission = 'visitors' | 'pageviews' | 'realtime' | 'history' | 'comparison';
type Settings = { enabled: boolean; permissions: Permission[]; token: string | null; updated_at: string | null };
const choices: { id: Permission; label: string; description: string }[] = [
  { id: 'visitors', label: 'Visitors', description: 'Unique visitors in the selected period.' },
  { id: 'pageviews', label: 'Page views', description: 'Total page views in the selected period.' },
  { id: 'realtime', label: 'Active visitors', description: 'Visitors seen in the last five minutes. Updates every 15 seconds.' },
  { id: 'history', label: 'Daily trends', description: 'Daily counts for the metrics you select above.' },
  { id: 'comparison', label: 'Previous period', description: 'Prior totals and percentage changes for selected metrics.' },
];

async function readSettings(response: Response): Promise<Settings> {
  if (response.redirected || !response.headers.get('content-type')?.includes('application/json')) throw new Error('Sign in to manage this project’s sharing settings.');
  const result = await response.json();
  if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Could not save sharing settings.');
  return result as Settings;
}

export default function ShareBuilder({ projectId, projectName, projectDomain }: { projectId: string; projectName: string; projectDomain: string }) {
  const [saved, setSaved] = useState<Settings | null>(null);
  const [enabled, setEnabled] = useState(false);
  const [permissions, setPermissions] = useState<Permission[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [reload, setReload] = useState(0);
  const [origin, setOrigin] = useState('');
  const [copied, setCopied] = useState('');
  const [installMode, setInstallMode] = useState<'api' | 'embed'>('api');
  const [format, setFormat] = useState('card');
  const [theme, setTheme] = useState<'light' | 'dark' | 'system'>('system');
  const [embedCode, setEmbedCode] = useState<'html' | 'nextjs'>('html');
  const [days, setDays] = useState(30);
  const endpoint = `/api/projects/${encodeURIComponent(projectId)}/public-sharing`;

  useEffect(() => {
    const controller = new AbortController();
    setOrigin(window.location.origin); setLoading(true); setError('');
    fetch(endpoint, { cache: 'no-store', signal: controller.signal })
      .then(readSettings).then(value => {
        if (!controller.signal.aborted) { setSaved(value); setEnabled(value.enabled); setPermissions(value.permissions); }
      }).catch(cause => { if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : 'Could not load sharing settings.'); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [endpoint, reload]);
  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(''), 2000);
    return () => clearTimeout(timer);
  }, [copied]);

  const token = saved?.enabled ? saved.token : null;
  const dirty = saved && (enabled !== saved.enabled || [...permissions].sort().join() !== [...saved.permissions].sort().join());
  const hasMetric = permissions.some(value => ['visitors', 'pageviews', 'realtime'].includes(value));
  const hasTotals = permissions.some(value => value === 'visitors' || value === 'pageviews');
  const apiUrl = token ? `${origin}/api/public/insights?${new URLSearchParams({ token, days: String(days) })}` : '';
  const embedUrl = token ? `${origin}/embed/insights?${new URLSearchParams({ token, days: String(days), theme, format })}` : '';
  const iframe = `<iframe\n  src="${embedUrl.replaceAll('&', '&amp;')}"\n  title="${projectName.replaceAll('&', '&amp;').replaceAll('"', '&quot;').replaceAll('<', '&lt;')} analytics"\n  width="${'224'}" height="${format === 'button' ? '196' : '280'}"\n  style="border:0;max-width:100%;border-radius:20px"\n  loading="lazy" referrerpolicy="no-referrer"\n></iframe>`;
  const frameTitle = JSON.stringify(projectName + ' analytics');
  const frameWidth = 224;
  const frameHeight = format === 'button' ? 196 : 280;
  const followsHost = theme === 'system';
  const nextjs = `'use client';\n\n${followsHost ? "import { useEffect, useState } from 'react';\nimport { useTheme } from 'next-themes';\n\n" : ''}export default function InsightsEmbed() {\n${followsHost ? "  const { resolvedTheme } = useTheme();\n  const [mounted, setMounted] = useState(false);\n  useEffect(() => setMounted(true), []);\n" : ''}  const src = new URL(${JSON.stringify(embedUrl)});\n${followsHost ? "  if (mounted && (resolvedTheme === 'dark' || resolvedTheme === 'light')) {\n    src.searchParams.set('theme', resolvedTheme);\n  }\n" : ''}  return (\n    <iframe\n      src={src.href}\n      title={${frameTitle}}\n      width={${frameWidth}}\n      height={${frameHeight}}\n      style={{ border: 0, maxWidth: '100%', borderRadius: 20 }}\n      loading="lazy"\n      referrerPolicy="no-referrer"\n    />\n  );\n}`;
  const snippet = installMode === 'api' ? '' : embedCode === 'nextjs' ? nextjs : iframe;
  const javascript = `const url = ${JSON.stringify(apiUrl)};\n\nasync function getAnalytics() {\n  const response = await fetch(url, { credentials: 'omit', cache: 'no-store' });\n  if (!response.ok) throw new Error('Analytics unavailable or private');\n  return response.json();\n}\n\nconst analytics = await getAnalytics();\n// Only the project owner's saved permissions are returned.\n// analytics.metrics: permitted visitors / pageviews totals\n// analytics.realtime?.active_visitors: last 5 minutes, if allowed\n// analytics.series / analytics.previous: present only if allowed\n// Refresh every analytics.refresh_interval_seconds while visible.\n// Stop displaying old values if access is revoked (404).`;
  const prompt = installMode === 'api'
    ? `Build a responsive public analytics section for ${projectDomain}, matching my website design, using this Zappa read-only API: ${apiUrl}. Fetch without login cookies or private API keys. Permissions currently saved by the project owner are: ${saved?.permissions.join(', ')}. Render only fields actually present in the response. metrics contains permitted visitor/pageview totals; realtime.active_visitors is present only when allowed and counts visitors seen in the last five minutes; series and previous are optional permissions. For a React time-series graph, run npm install liveline and use the actual Liveline component (https://benji.org/liveline), with a smooth accent line, subtle fill and endpoint pulse, explicit light/dark theme, and reduced-motion support. Convert observed daily UTC dates to Unix seconds and set the window to the complete ${days}-day period; plot only permitted, finite daily counts. Do not use Liveline's default 30-second window, shift timestamps, fabricate live points, bridge missing days, or extend stale history into current traffic. Keep period totals from metrics, never sum daily visitors. Never show missing fields as zero or invent numbers. Refresh according to refresh_interval_seconds (15 seconds) while visible and clean up timers. Include loading, empty and error states. On 404, immediately clear previously displayed analytics and show that sharing is private or revoked. On other failures label any retained data as stale.\n\n${javascript}`
    : `Add this Zappa analytics iframe for ${projectDomain} to my website, matching its layout. Preserve its source URL, accessible title, responsive maximum width, height and referrer policy. The card fetches permitted live data every 15 seconds and stops showing it when the owner makes sharing private.\n\n${snippet}`;

  function togglePermission(permission: Permission) {
    setPermissions(current => {
      let next = current.includes(permission) ? current.filter(value => value !== permission) : [...current, permission];
      if (!next.includes('visitors') && !next.includes('pageviews')) next = next.filter(value => value !== 'history' && value !== 'comparison');
      return next;
    });
    setMessage('');
  }
  async function save(makePrivate = false) {
    setBusy(true); setError(''); setMessage('');
    try {
      const result = await readSettings(await fetch(endpoint, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enabled: makePrivate ? false : enabled, permissions: makePrivate ? saved?.permissions ?? permissions : permissions }),
      }));
      setSaved(result); setEnabled(result.enabled); setPermissions(result.permissions);
      setMessage(result.enabled ? 'Saved. Your public API is live with exactly these permissions.' : 'Saved as private. Public API access and all previous links are blocked.');
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not save sharing settings.'); }
    finally { setBusy(false); }
  }
  async function copy(value: string, kind: string) {
    try { await navigator.clipboard.writeText(value); setCopied(kind); }
    catch { setError('Clipboard unavailable. Select and copy the URL or code below.'); }
  }

  return <section className={`${s.page} ${s.projectPage}`} aria-labelledby="sharing-heading">
    <Link className={s.projectBack} href={`/dashboard/home?projectId=${encodeURIComponent(projectId)}#overview`}><ArrowLeft size={14} />{projectName} <span> / Sharing</span></Link>
    <header className={s.projectHeading}><div><div className={s.pageTitle}><Share2 size={17} /><h1 id="sharing-heading">Share insights</h1></div><p>Choose what the world can see from <strong>{projectDomain}</strong>.</p></div><span className={s.visibilityBadge} data-public={saved?.enabled || undefined}>{saved?.enabled ? <Globe size={13} /> : <Lock size={13} />}{loading ? 'Loading…' : saved?.enabled ? 'Public' : 'Private'}</span></header>
    {error && <p className={s.settingsError} role="alert">{error} {!saved && <button type="button" onClick={() => setReload(value => value + 1)}>Retry</button>}</p>}
    {loading ? <p className={s.loading} role="status">Loading project sharing settings…</p> : saved && <>
      <div className={s.sharingLayout}>
        <div className={`${dashboard.settingCard} ${s.settings}`}>
          <fieldset disabled={busy}><legend>Project visibility</legend><div className={s.visibilityOptions}>{[false, true].map(value => <Button variant="outline" type="button" key={String(value)} aria-pressed={enabled === value} onClick={() => { setEnabled(value); setMessage(''); }}>{value ? <Globe size={15} /> : <Lock size={15} />}{value ? 'Public' : 'Private'}</Button>)}</div><p className={s.fieldHelp}>{enabled ? 'Anyone with the public API link can view the selected analytics.' : 'Only you can access analytics in this project.'}</p></fieldset>
          <fieldset className={s.permissionList} disabled={busy}><legend>What can be shared?</legend>{choices.map(choice => <label key={choice.id}><input type="checkbox" checked={permissions.includes(choice.id)} disabled={(choice.id === 'history' || choice.id === 'comparison') && !hasTotals} onChange={() => togglePermission(choice.id)} /><span><strong>{choice.label}</strong><small>{choice.description}</small></span></label>)}</fieldset>
          <div className={s.note}><Lock size={15} /><p>Private by default. No visitor identities, URLs, events, revenue, or private API keys are exposed. Permissions are checked on every public request.</p></div>
          {enabled && !hasMetric && <p className={s.settingsError}>Select at least one metric to make analytics public.</p>}
          <div className={s.saveActions}><Button type="button" disabled={busy || !!(enabled && !hasMetric) || !dirty} onClick={() => void save()}>{busy ? 'Saving…' : 'Save changes'}</Button>{saved.enabled && <Button type="button" variant="outline" disabled={busy} onClick={() => void save(true)}><Lock size={13} />Make private now</Button>}</div>
          <p className={s.saveStatus} role="status">{message || (dirty ? 'Unsaved changes. The API still uses your saved permissions.' : saved.enabled ? 'Your API is public. You can make it private at any time.' : 'Your analytics are private. Save with Public selected to get an API URL.')}</p>
        </div>
        <div className={s.previewRail}><section className={`${dashboard.settingCard} ${s.previewSection}`} aria-label="Insights card preview"><div className={s.previewHeader}><h2>Live preview</h2><span><Radio size={12} />{token ? 'Refreshes every 15s' : 'Private'}</span></div><div className={s.previewCanvas}><div className={s.cardWrap}><InsightsCard key={token || 'private'} token={token || ''} theme={theme} days={days} compact={format === 'button'} /></div></div><p className={s.previewCaption}>{token ? 'Preview reflects saved public permissions.' : 'Your preview will show live data once you publish.'}</p></section></div>
      </div>
      <section className={`${dashboard.settingCard} ${s.apiSection}`} aria-labelledby="public-api-heading"><div className={s.codeHeading}><div><h2 id="public-api-heading">Public analytics API</h2><p>Use live project data in your own website, chart, or card.</p></div><Code2 size={18} /></div>
        {!token ? <div className={s.privateApi}><Lock size={20} /><div><strong>No public access</strong><p>Select Public, choose your permissions, and save changes to get your live API URL.</p></div></div> : <>
          <div className={s.apiEndpoint}><label htmlFor="public-analytics-url">Public read-only API URL</label><div><input id="public-analytics-url" readOnly value={apiUrl} onFocus={event => event.currentTarget.select()} /><Button type="button" variant="outline" onClick={() => void copy(apiUrl, 'api-url')}>{copied === 'api-url' ? <Check size={14} /> : <Copy size={14} />}{copied === 'api-url' ? 'Copied' : 'Copy API URL'}</Button><Button variant="outline" size="icon" asChild><a href={apiUrl} target="_blank" rel="noreferrer" aria-label="Open live public analytics JSON"><ArrowUpRight size={17} /></a></Button></div><p>No login needed · only saved permissions · fresh data on every request · revoke at any time</p></div>
          <div className={s.integrationControls}><div className={s.segmented} role="group" aria-label="Integration method"><button type="button" aria-pressed={installMode === 'api'} onClick={() => setInstallMode('api')}>Public API</button><button type="button" aria-pressed={installMode === 'embed'} onClick={() => setInstallMode('embed')}>Embed card</button></div><div className={s.segmented} role="group" aria-label="Reporting period">{[7, 30, 90].map(value => <button type="button" key={value} aria-pressed={days === value} onClick={() => setDays(value)}>{value} days</button>)}</div></div>
          {installMode === 'embed' && <div className={s.integrationControls}><div className={s.segmented} role="group" aria-label="Appearance">{(['system', 'light', 'dark'] as const).map(value => <button key={value} type="button" aria-pressed={theme === value} onClick={() => setTheme(value)}>{value === 'system' ? 'System' : value === 'light' ? 'Light' : 'Dark'}</button>)}</div><div className={s.segmented} role="group" aria-label="Card format">{['card', 'button'].map(value => <button key={value} type="button" aria-pressed={format === value} onClick={() => setFormat(value)}>{value === 'card' ? 'Full card' : 'Compact badge'}</button>)}</div></div>}
          {installMode === 'embed' && <div className={s.integrationControls}>
            <div className={s.segmented} role="group" aria-label="Embed code format">
              <button type="button" aria-pressed={embedCode === 'html'} onClick={() => setEmbedCode('html')}>HTML</button>
              <button type="button" aria-pressed={embedCode === 'nextjs'} onClick={() => setEmbedCode('nextjs')}>Next.js</button>
            </div>
            {embedCode === 'nextjs' && followsHost && <p className={s.fieldHelp}>Uses your app’s next-themes provider when available and falls back to the device theme.</p>}
          </div>}
          <div className={s.codeBox}><pre tabIndex={0}><code>{installMode === 'api' ? javascript : snippet}</code></pre><Button type="button" variant="outline" size="sm" onClick={() => void copy(installMode === 'api' ? javascript : snippet, 'code')}>{copied === 'code' ? <Check size={14} /> : <Copy size={14} />}{copied === 'code' ? 'Copied' : 'Copy code'}</Button></div>
          <div className={s.aiInstall}><div><h3>Add with AI</h3><p>Copy a prompt containing this project’s API and saved permissions for your website builder.</p></div><Button type="button" variant="outline" onClick={() => void copy(prompt, 'prompt')}>{copied === 'prompt' ? <Check size={14} /> : <Copy size={14} />}{copied === 'prompt' ? 'Prompt copied' : 'Copy AI prompt'}</Button><details><summary>Preview prompt</summary><textarea aria-label="Website builder AI prompt" readOnly value={prompt} rows={7} onFocus={event => event.currentTarget.select()} /></details></div>
          <p className={s.permissionFootnote}>Active visitors means distinct visitors seen in the last five minutes. Custom interfaces should refresh every 15 seconds. Making this project private revokes this URL; publishing again creates a new one.</p>
        </>}
      </section>
    </>}
  </section>;
}
