'use client';

import { useEffect, useId, useState } from 'react';
import { TrafficSparkline } from './TrafficSparkline';
import type { TrafficPoint } from './traffic-chart-data';
import glass from './traffic-insights.module.css';

export type { TrafficPoint } from './traffic-chart-data';
type Report = {
  metrics: { visitors?: number; pageviews?: number };
  realtime?: { active_visitors: number };
  series?: TrafficPoint[];
  refresh_interval_seconds?: number;
};

export default function TrafficInsights({ apiUrl, days = 30, theme = 'system', compact = false }: {
  apiUrl?: string; days?: number; theme?: 'light' | 'dark' | 'system'; compact?: boolean;
}) {
  const [result, setResult] = useState<{ url: string; report?: Report; error?: string }>();
  const heading = useId();
  useEffect(() => {
    if (!apiUrl) return;
    let timer: ReturnType<typeof setTimeout>;
    let interval = 15_000;
    let revoked = false;
    let request: AbortController | undefined;
    const refresh = async () => {
      clearTimeout(timer);
      if (document.hidden || request || revoked) return;
      const controller = new AbortController();
      request = controller;
      try {
        const response = await fetch(apiUrl, { credentials: 'omit', cache: 'no-store', signal: controller.signal });
        if (response.status === 404 || response.status === 403) {
          revoked = true;
          setResult({ url: apiUrl, error: 'These analytics are private.' });
          return;
        }
        if (!response.ok) throw new Error('Analytics unavailable.');
        const report: Report = await response.json();
        if (controller.signal.aborted) return;
        const seconds = report.refresh_interval_seconds;
        if (typeof seconds === 'number' && Number.isFinite(seconds) && seconds > 0) interval = seconds * 1000;
        setResult({ url: apiUrl, report });
      } catch {
        if (!controller.signal.aborted) setResult({ url: apiUrl, error: 'Analytics unavailable.' });
      } finally {
        request = undefined;
        if (!controller.signal.aborted && !document.hidden && !revoked) timer = setTimeout(refresh, interval);
      }
    };
    const visibility = () => {
      clearTimeout(timer);
      if (!document.hidden) void refresh();
    };
    void refresh();
    document.addEventListener('visibilitychange', visibility);
    return () => {
      request?.abort();
      clearTimeout(timer);
      document.removeEventListener('visibilitychange', visibility);
    };
  }, [apiUrl]);

  const current = apiUrl && result?.url === apiUrl ? result : undefined;
  const report = current?.report;
  const { visitors, pageviews } = report?.metrics ?? {};
  const online = report?.realtime?.active_visitors;
  const loading = Boolean(apiUrl && !current);
  const chartMetric = report?.series?.some(point => typeof point.visitors === 'number') ? 'visitors' : 'pageviews';
  const hasSeries = report?.series?.some(point => typeof point[chartMetric] === 'number' && Number.isFinite(point[chartMetric]));
  const hasData = visitors !== undefined || pageviews !== undefined || Boolean(online) || hasSeries;

  return <article className={glass.widget} data-theme-mode={theme} aria-labelledby={heading} aria-busy={loading}>
    <header className="flex items-center justify-between gap-2">
      <h2 id={heading} className="m-0 text-sm font-semibold">{visitors !== undefined || !report ? 'Visitors' : 'Traffic'}</h2>
      <a className={glass.brand} href="https://zappa.in" target="_blank" rel="noopener noreferrer">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/favicon.ico" alt="" width={12} height={12} /> zappa.in ↗
      </a>
    </header>
    <p className={glass.period}>Last {days} days</p>
    {loading ? <div role="status" aria-label="Loading analytics" className={glass.skeleton} /> :
      !hasData ? <p className={glass.state} role="status">{current?.error ?? (apiUrl ? 'No analytics to show yet.' : 'Publish analytics to see your live widget.')}</p> :
        <>
          <div className={glass.metrics}>
            {visitors !== undefined && <strong aria-label={visitors.toLocaleString() + ' visitors'}>{visitors.toLocaleString()}</strong>}
            {pageviews !== undefined && <span>Page views <b>{pageviews.toLocaleString()}</b></span>}
          </div>
          {typeof online === 'number' && online > 0 && <div className={glass.online}><i aria-hidden="true" />{online.toLocaleString()} online</div>}
          {!compact && hasSeries && report?.series && <TrafficSparkline key={apiUrl} points={report.series} metric={chartMetric} days={days} theme={theme} />}
        </>}
  </article>;
}
