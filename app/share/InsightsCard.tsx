'use client';

import { useEffect, useState } from 'react';
import { LineChart, Line, ResponsiveContainer, Tooltip, XAxis } from 'recharts';
import { ChartNoAxesCombined, ArrowUpRight } from 'lucide-react';
import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from '@/components/ui/table';
import s from './share.module.css';

type Metric = 'visitors' | 'pageviews';
type Metrics = Partial<Record<Metric, number>>;
export type Insights = { metrics: Metrics; previous?: Metrics; series?: (Metrics & { date: string })[]; realtime?: { active_visitors: number; window_seconds: number }; refresh_interval_seconds?: number; generated_at?: string };
const sample: Insights = {
  metrics: { visitors: 4671, pageviews: 8027 }, previous: { visitors: 1934, pageviews: 3595 },
  series: [1050, 480, 310, 760, 430, 450, 330].map((pageviews, i) => ({ date: `2026-12-${String(12 + i).padStart(2, '0')}`, pageviews, visitors: [720, 370, 300, 540, 350, 350, 330][i] })),
};
const labels: Record<Metric, string> = { visitors: 'Visitors', pageviews: 'Views' };
const metricKeys: Metric[] = ['visitors', 'pageviews'];

function demoReport(permissions?: string[]): Insights {
  if (!permissions) return sample;
  const allowed = metricKeys.filter(key => permissions.includes(key));
  return {
    metrics: Object.fromEntries(allowed.map(key => [key, sample.metrics[key]])),
    ...(permissions.includes('comparison') ? { previous: Object.fromEntries(allowed.map(key => [key, sample.previous?.[key]])) } : {}),
    ...(permissions.includes('history') && allowed.length ? { series: sample.series?.map(row => ({ date: row.date, ...Object.fromEntries(allowed.map(key => [key, row[key]])) })) } : {}),
    ...(permissions.includes('realtime') ? { realtime: { active_visitors: 7, window_seconds: 300 } } : {}),
  };
}

export default function InsightsCard({ token = '', days = 7, theme = 'light', compact = false, demo = false, embedded = false, previewPermissions }: {
  token?: string; days?: number; theme?: 'light' | 'dark' | 'system'; compact?: boolean; demo?: boolean; embedded?: boolean; previewPermissions?: string[];
}) {
  const [data, setData] = useState<Insights | null>(null);
  const [error, setError] = useState('');
  const [updated, setUpdated] = useState(false);
  const [hidden, setHidden] = useState<string[]>([]);
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    setData(null); setError(''); setUpdated(false);
    if (demo || !token) return;
    const controller = new AbortController();
    let busy = false;
    let revoked = false;
    async function refresh() {
      if (busy || revoked || document.visibilityState === 'hidden') return;
      busy = true;
      try {
        const response = await fetch(`/api/public/insights?${new URLSearchParams({ token, days: String(days) })}`, { cache: 'no-store', signal: controller.signal });
        if (response.status === 404 || response.status === 403) {
          if (!controller.signal.aborted) {
            // Never retain private or no-longer-permitted metrics after revocation.
            setData(null); setUpdated(false); revoked = true;
            setError('These analytics are private or this link has been revoked.');
          }
          return;
        }
        if (!response.ok) throw new Error('Could not update insights.');
        const next = await response.json() as Insights;
        if (!controller.signal.aborted) { setData(next); setError(''); setUpdated(true); }
      } catch (cause) {
        if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : 'Insights unavailable.');
      } finally { busy = false; }
    }
    void refresh();
    const timer = window.setInterval(() => void refresh(), 15_000);
    document.addEventListener('visibilitychange', refresh);
    return () => { controller.abort(); clearInterval(timer); document.removeEventListener('visibilitychange', refresh); };
  }, [token, days, demo, retry]);
  const report = demo ? demoReport(previewPermissions) : data;
  const metrics = metricKeys.filter(key => typeof report?.metrics[key] === 'number');
  const series = report?.series;
  const toggle = (key: string) => setHidden(value => value.includes(key) ? value.filter(item => item !== key) : [...value.filter(item => item !== key), key]);
  const status = demo ? 'Sample data' : error ? 'Unavailable' : updated ? 'Updates every 15s' : token ? 'Connecting…' : 'Private analytics';
  const card = <article className={s.card} data-card-theme={theme} data-compact={compact || undefined} aria-label="Website traffic insights">
    <header className={s.cardHeader}><h2><ChartNoAxesCombined size={26} strokeWidth={1.6} /><span>Insights</span></h2><span>Last {days} days</span></header>
    {report ? <>
      {report.realtime && <div className={s.activeVisitors}><i /><strong>{report.realtime.active_visitors.toLocaleString('en-US')}</strong><span>active visitors <small>Last 5 minutes</small></span></div>}
      {metrics.length > 0 && <div className={s.metrics} style={{ gridTemplateColumns: `repeat(${metrics.length}, minmax(0, 1fr))` }}>{metrics.map(key => {
        const previous = report.previous?.[key];
        const value = report.metrics[key]!;
        const change = previous ? (value - previous) / previous * 100 : null;
        return <div key={key}><span>{labels[key]}</span><div><strong>{value.toLocaleString('en-US')}</strong>{previous !== undefined && <small data-down={change !== null && change < 0 || undefined}>{change === null ? 'No prior data' : `${change < 0 ? '▼' : '▲'} ${Math.abs(change).toFixed(1)}%`}</small>}</div></div>;
      })}</div>}
      {!compact && series && metrics.length > 0 && <>
        <div className={s.legend}>{metrics.map(key => <button type="button" key={key} aria-pressed={!hidden.includes(key)} onClick={() => toggle(key)} data-series={key}><i />{labels[key]}</button>)}</div>
        <div className={s.chart} role="img" aria-label="Daily traffic trends. Use the data table below for exact values."><ResponsiveContainer width="100%" height="100%"><LineChart data={series} margin={{ top: 12, right: 8, bottom: 8, left: 8 }}><XAxis dataKey="date" hide /><Tooltip contentStyle={{ background: 'var(--card-paper)', color: 'var(--card-ink)', border: '1px solid var(--card-line)', borderRadius: 8, fontSize: 12 }} labelFormatter={label => String(label)} />{metrics.includes('visitors') && <Line name="Visitors" type="monotone" dataKey="visitors" stroke="#2186ff" strokeWidth={2.2} dot={false} hide={hidden.includes('visitors')} isAnimationActive={false} />}{metrics.includes('pageviews') && <Line name="Views" type="monotone" dataKey="pageviews" stroke="var(--card-ink)" strokeWidth={2.2} dot={false} hide={hidden.includes('pageviews')} isAnimationActive={false} />}</LineChart></ResponsiveContainer></div>
        <details className={s.dataTable}><summary>View daily data</summary><Table aria-label="Daily traffic"><TableHeader><TableRow><TableHead>Date (UTC)</TableHead>{metrics.map(key => <TableHead key={key}>{labels[key]}</TableHead>)}</TableRow></TableHeader><TableBody>{series.map(point => <TableRow key={point.date}><TableCell>{point.date}</TableCell>{metrics.map(key => <TableCell key={key}>{point[key]?.toLocaleString('en-US') ?? '—'}</TableCell>)}</TableRow>)}</TableBody></Table></details>
      </>}
      {!metrics.length && !report.realtime && <p className={s.cardState}>Select a metric to preview your card.</p>}
    </> : <div className={s.cardState} role="status">{error || (token ? 'Loading insights…' : 'These analytics are private.')}</div>}
    <footer className={s.cardFooter}><span aria-live="polite"><i data-active={!demo && updated && !error || undefined} />{status}</span><a href="https://zappa.in" target="_blank" rel="noopener noreferrer">Zappa. <ArrowUpRight size={12} /></a></footer>
    {error && <div className={s.error} role="status">{data && 'Showing a previous update. '}<button type="button" onClick={() => setRetry(value => value + 1)}>Retry</button></div>}
  </article>;
  return embedded ? <main className={s.embed}>{card}</main> : card;
}
