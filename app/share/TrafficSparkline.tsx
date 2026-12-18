'use client';

import { useId, useState } from 'react';
import type { TrafficPoint } from './TrafficInsights';
import s from './traffic-insights.module.css';

export function TrafficSparkline({ points }: { points: TrafficPoint[] }) {
  const id = useId();
  const [active, setActive] = useState<number | null>(null);
  const values = points.flatMap(point => typeof point.visitors === 'number' ? [point.visitors] : []);
  const min = Math.min(...values);
  const range = Math.max(1, Math.max(...values) - min);
  const x = (index: number) => 2 + index * 188 / Math.max(1, points.length - 1);
  const y = (value: number) => 45 - (value - min) * 41 / range;
  const segments: string[][] = [];
  let segment: string[] = [];
  points.forEach((point, index) => {
    if (point.visitors === undefined) { segment = []; return; }
    if (!segment.length) segments.push(segment);
    segment.push(x(index) + ',' + y(point.visitors));
  });
  const selected = active === null ? undefined : points[active];
  const selectedX = active === null ? 0 : x(active);

  return <div className={s.sparkline}>
    <svg viewBox="0 0 192 48" preserveAspectRatio="none" aria-hidden="true">
      <defs><linearGradient id={id} x1="0%" y1="0%" x2="0%" y2="100%"><stop stopColor="currentColor" stopOpacity=".16" /><stop offset="1" stopColor="currentColor" stopOpacity="0" /></linearGradient></defs>
      {segments.map((coords, index) => <g key={index}>
        <polygon fill={'url(#' + id + ')'} points={coords.join(' ') + ' ' + coords.at(-1)?.split(',')[0] + ',48 ' + coords[0].split(',')[0] + ',48'} />
        <polyline points={coords.join(' ')} fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
      </g>)}
      {selected?.visitors !== undefined && <><line x1={selectedX} x2={selectedX} y1="0" y2="48" stroke="currentColor" opacity=".25" /><circle cx={selectedX} cy={y(selected.visitors)} r="2.5" fill="currentColor" /></>}
    </svg>
    <button type="button" className={s.graphControl} aria-label="Daily visitors chart. Use left and right arrows to inspect dates." aria-describedby={selected ? id + '-detail' : undefined}
      onPointerMove={event => { const box = event.currentTarget.getBoundingClientRect(); setActive(Math.max(0, Math.min(points.length - 1, Math.round((event.clientX - box.left) / box.width * (points.length - 1))))); }}
      onPointerLeave={event => { if (event.pointerType !== 'touch') setActive(null); }}
      onPointerDown={event => { if (event.pointerType === 'touch') { const box = event.currentTarget.getBoundingClientRect(); setActive(Math.max(0, Math.min(points.length - 1, Math.round((event.clientX - box.left) / box.width * (points.length - 1))))); } }}
      onClick={event => { if (event.detail === 0) setActive(index => index === null ? points.length - 1 : null); }}
      onBlur={() => setActive(null)}
      onKeyDown={event => {
        if (event.key === 'Escape') { setActive(null); return; }
        if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
        event.preventDefault();
        setActive(index => index === null ? points.length - 1 : Math.max(0, Math.min(points.length - 1, index + (event.key === 'ArrowRight' ? 1 : -1))));
      }}
    />
    {selected && <><span className={s.guide} style={{ left: selectedX / 192 * 100 + '%' }} aria-hidden="true" />
      <div id={id + '-detail'} className={s.tooltip} role="status">
        <time>{selected.date}</time>{selected.visitors !== undefined && <span>Visitors <b>{selected.visitors.toLocaleString()}</b></span>}
        {selected.pageviews !== undefined && <span>Views <b>{selected.pageviews.toLocaleString()}</b></span>}
      </div></>}
  </div>;
}
