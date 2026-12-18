'use client';

import { useEffect, useState } from 'react';
import { LineChart, Line, ResponsiveContainer, Tooltip, XAxis } from 'recharts';
import { ChartNoAxesCombined, ArrowUpRight } from 'lucide-react';
import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from '@/components/ui/table';
import s from './share.module.css';

type Metrics = { visitors: number; pageviews: number };
export type Insights = { metrics: Metrics; previous: Metrics; series: (Metrics & { date: string })[] };
const sample: Insights = {
  metrics: { visitors: 4671, pageviews: 8027 }, previous: { visitors: 1934, pageviews: 3595 },
  series: [1050, 480, 310, 760, 430, 450, 330].map((pageviews, i) => ({ date: `2026-12-${String(12 + i).padStart(2, '0')}`, pageviews, visitors: [720, 370, 300, 540, 350, 350, 330][i] })),
};

export default function InsightsCard({ token = '', days = 7, theme = 'light', compact = false, demo = false, embedded = false }: {
  token?: string; days?: number; theme?: 'light' | 'dark'; compact?: boolean; demo?: boolean; embedded?: boolean;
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
    async function refresh() {
      if (busy || document.visibilityState === 'hidden') return;
      busy = true;
      try {
        const response = await fetch(`/api/public/insights?${new URLSearchParams({ token, days: String(days) })}`, { cache: 'no-store', signal: controller.signal });
        if (!response.ok) throw new Error(response.status === 404 || response.status === 403 ? 'This share link is unavailable or expired.' : 'Could not update insights.');
        const next = await response.json() as Insights;
        if (!controller.signal.aborted) { setData(next); setError(''); setUpdated(true); }
      } catch (cause) {
        if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : 'Insights unavailable.');
      } finally { busy = false; }
    }
    void refresh();
    const timer = window.setInterval(() => void refresh(), 30_000);
    document.addEventListener('visibilitychange', refresh);
    return () => { controller.abort(); clearInterval(timer); document.removeEventListener('visibilitychange', refresh); };
  }, [token, days, demo, retry]);
  const report = demo ? sample : data;
  const toggle = (key: string) => setHidden(value => value.includes(key) ? value.filter(item => item !== key) : value.length ? [key] : [...value, key]);
  const status = demo ? 'Sample data' : error ? 'Update failed' : updated ? 'Updates every 30s' : token ? 'Connecting…' : 'No share link';
  const card = <article className={s.card} data-card-theme={theme} data-compact={compact || undefined} aria-label="Website traffic insights">
    <header className={s.cardHeader}><h2><ChartNoAxesCombined size={26} strokeWidth={1.6} /><span>Insights</span></h2><span>Last {days} days</span></header>
    {report ? <>
      <div className={s.metrics}>{(['visitors', 'pageviews'] as const).map(key => {
        const previous = report.previous[key];
        const change = previous ? (report.metrics[key] - previous) / previous * 100 : null;
        return <div key={key}><span>{key === 'visitors' ? 'Visitors' : 'Views'}</span><div><strong>{report.metrics[key].toLocaleString('en-US')}</strong><small data-down={change !== null && change < 0 || undefined}>{change === null ? 'No prior data' : `${change < 0 ? '▼' : '▲'} ${Math.abs(change).toFixed(1)}%`}</small></div></div>;
      })}</div>
      {!compact && <>
        <div className={s.legend}>{[['visitors', 'Visitors'], ['pageviews', 'Views']].map(([key, label]) => <button type="button" key={key} aria-pressed={!hidden.includes(key)} onClick={() => toggle(key)} data-series={key}><i />{label}</button>)}</div>
        <div className={s.chart} role="img" aria-label="Daily visitor and view trends. Use the data table below for exact values."><ResponsiveContainer width="100%" height="100%"><LineChart data={report.series} margin={{ top: 12, right: 8, bottom: 8, left: 8 }}><XAxis dataKey="date" hide /><Tooltip contentStyle={{ background: 'var(--card-paper)', color: 'var(--card-ink)', border: '1px solid var(--card-line)', borderRadius: 8, fontSize: 12 }} labelFormatter={label => String(label)} /><Line name="Visitors" type="monotone" dataKey="visitors" stroke="#2186ff" strokeWidth={2.2} dot={false} hide={hidden.includes('visitors')} isAnimationActive={false} /><Line name="Views" type="monotone" dataKey="pageviews" stroke="var(--card-ink)" strokeWidth={2.2} dot={false} hide={hidden.includes('pageviews')} isAnimationActive={false} /></LineChart></ResponsiveContainer></div>
        <details className={s.dataTable}><summary>View daily data</summary><Table aria-label="Daily traffic"><TableHeader><TableRow><TableHead>Date (UTC)</TableHead><TableHead>Visitors</TableHead><TableHead>Views</TableHead></TableRow></TableHeader><TableBody>{report.series.map(point => <TableRow key={point.date}><TableCell>{point.date}</TableCell><TableCell>{point.visitors.toLocaleString('en-US')}</TableCell><TableCell>{point.pageviews.toLocaleString('en-US')}</TableCell></TableRow>)}</TableBody></Table></details>
      </>}
    </> : <div className={s.cardState} role="status">{error || (token ? 'Loading insights…' : 'Create a share link to show live insights.')}</div>}
    <footer className={s.cardFooter}><span aria-live="polite"><i data-active={!demo && updated && !error || undefined} />{status}</span><a href="https://zappa.in" target="_blank" rel="noopener noreferrer">Zappa. <ArrowUpRight size={12} /></a></footer>
    {error && <div className={s.error} role="status">{error} {data && 'Showing the last successful update.'} <button type="button" onClick={() => setRetry(value => value + 1)}>Retry</button></div>}
  </article>;
  return embedded ? <main className={s.embed}>{card}</main> : card;
}

