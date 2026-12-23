'use client';

import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import { Liveline, type HoverPoint } from 'liveline';
import { nearestTrafficPoint, trafficChartData, trafficWindowSeconds, type TrafficMetric, type TrafficPoint } from './traffic-chart-data';
import s from './traffic-insights.module.css';

const dayLabel = (time: number) => new Date(time * 1000).toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' });

export function TrafficSparkline({ points, metric = 'visitors', days = 30, theme = 'system' }: {
  points: TrafficPoint[]; metric?: TrafficMetric; days?: number; theme?: 'light' | 'dark' | 'system';
}) {
  const detailId = useId();
  const [appearance, setAppearance] = useState({ dark: false, reducedMotion: false });
  const [active, setActive] = useState<number | null>(null);
  const pointerIndex = useRef<number | null>(null);
  const chart = useMemo(() => trafficChartData(points, metric, days), [points, metric, days]);
  const label = metric === 'visitors' ? 'visitors' : 'page views';

  useEffect(() => {
    const dark = window.matchMedia('(prefers-color-scheme: dark)');
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    const update = () => setAppearance({ dark: theme === 'dark' || (theme === 'system' && dark.matches), reducedMotion: motion.matches });
    update();
    dark.addEventListener('change', update);
    motion.addEventListener('change', update);
    return () => { dark.removeEventListener('change', update); motion.removeEventListener('change', update); };
  }, [theme]);

  const onHover = useCallback((point: HoverPoint | null) => {
    const next = point ? nearestTrafficPoint(chart.data, point.time) : null;
    pointerIndex.current = next;
    setActive(current => current === next ? current : next);
  }, [chart.data]);
  // The visual curve interpolates, but its tooltip describes the nearest real
  // daily bucket rather than presenting fractional, unobserved visitors.
  const formatValue = useCallback((value: number) => (pointerIndex.current === null ? Math.round(value) : chart.data[pointerIndex.current]?.value ?? value).toLocaleString('en-US'), [chart.data]);
  const formatTime = useCallback((time: number) => {
    const index = nearestTrafficPoint(chart.data, time);
    return dayLabel(chart.data[index]?.time ?? time);
  }, [chart.data]);
  const selected = active === null ? undefined : chart.data[active];
  const latest = chart.data.at(-1);

  if (!chart.canPlot) return <div className={s.chartFallback} role="status">
    {chart.gaps ? 'Daily history is incomplete.' : !chart.current && latest ? `Last recorded day: ${dayLabel(latest.time)}.` : latest ? `${dayLabel(latest.time)} · ${latest.value.toLocaleString()} ${label}.` : 'No daily history available.'}
  </div>;

  return <div className={s.sparkline} role="group" aria-label={`Daily ${label} chart. Use left and right arrows to inspect dates.`}
    tabIndex={0} aria-describedby={detailId}
    onBlur={() => setActive(null)}
    onKeyDown={event => {
      if (event.key === 'Escape') { setActive(null); return; }
      if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
      event.preventDefault();
      setActive(index => event.key === 'Home' ? 0 : event.key === 'End' || index === null ? chart.data.length - 1 : Math.max(0, Math.min(chart.data.length - 1, index + (event.key === 'ArrowRight' ? 1 : -1))));
    }}>
    <div className={s.chartCanvas} aria-hidden="true">
      <Liveline data={chart.data} value={latest!.value} window={trafficWindowSeconds(days)}
        theme={appearance.dark ? 'dark' : 'light'} color={appearance.dark ? '#ffe0d8' : '#c0391b'}
        grid={false} badge={false} momentum={false} fill pulse={!appearance.reducedMotion}
        scrub lineWidth={2} padding={{ top: 12, right: 12, bottom: 25, left: 5 }}
        lerpSpeed={appearance.reducedMotion ? 1 : 0.08} formatTime={formatTime} formatValue={formatValue}
        onHover={onHover} tooltipY={8} style={{ height: 108 }} />
    </div>
    <div className={s.chartDates} aria-label="Observed date range">
      <time dateTime={new Date(chart.data[0].time * 1000).toISOString().slice(0, 10)}>{dayLabel(chart.data[0].time)}</time>
      <time dateTime={new Date(latest!.time * 1000).toISOString().slice(0, 10)}>{dayLabel(latest!.time)}</time>
    </div>
    <p id={detailId} className={s.chartDetail} aria-live="polite" aria-atomic="true">
      {selected ? `${dayLabel(selected.time)} · ${selected.value.toLocaleString()} ${label}` : `Daily ${label} · UTC`}
    </p>
  </div>;
}
