import type { LivelinePoint } from 'liveline';

export type TrafficPoint = { date: string; visitors?: number; pageviews?: number };
export type TrafficMetric = 'visitors' | 'pageviews';
export const DAY_SECONDS = 86_400;

// Liveline 0.0.7 reserves 1.5% of the unbadged viewport after its live tip.
// Compensate in the display window so even a 90-day range, or a UTC day close
// to midnight, keeps its earliest observed bucket visible. Data is unchanged.
export const trafficWindowSeconds = (days: number) => days * DAY_SECONDS / (1 - 0.015);

/** Adapt observed UTC day buckets without filling missing permissions or dates. */
export function trafficChartData(points: TrafficPoint[], metric: TrafficMetric, days: number, now = Date.now() / 1000) {
  const today = Math.floor(now / DAY_SECONDS) * DAY_SECONDS;
  const firstDay = today - (days - 1) * DAY_SECONDS;
  const observations = new Map<number, number>();
  for (const point of points) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(point.date)) continue;
    const time = Date.parse(point.date + 'T00:00:00Z') / 1000;
    const value = point[metric];
    if (!Number.isFinite(time) || new Date(time * 1000).toISOString().slice(0, 10) !== point.date ||
      time < firstDay || time > today || typeof value !== 'number' || !Number.isFinite(value) || value < 0) continue;
    observations.set(time, value);
  }
  const data: LivelinePoint[] = [...observations].sort(([a], [b]) => a - b).map(([time, value]) => ({ time, value }));
  const gaps = data.some((point, index) => index > 0 && point.time - data[index - 1].time !== DAY_SECONDS);
  // Liveline extends the latest value to now. Only today's current bucket may
  // do that; an old snapshot must never imply newly observed traffic.
  const current = data.at(-1)?.time === today;
  return { data, gaps, current, canPlot: data.length >= 2 && !gaps && current };
}

export function nearestTrafficPoint(data: LivelinePoint[], time: number) {
  if (!data.length) return -1;
  let nearest = 0;
  for (let index = 1; index < data.length; index += 1) {
    if (Math.abs(data[index].time - time) < Math.abs(data[nearest].time - time)) nearest = index;
  }
  return nearest;
}
