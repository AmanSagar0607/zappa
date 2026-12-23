import TrafficInsights from './TrafficInsights';

export default function InsightsCard({ token, days = 30, theme, compact, embedded }: {
  token?: string; days?: number; theme?: 'light' | 'dark' | 'system'; compact?: boolean; embedded?: boolean;
}) {
  const apiUrl = token ? '/api/public/insights?' + new URLSearchParams({ token, days: String(days) }) : undefined;
  const card = <TrafficInsights apiUrl={apiUrl} days={days} theme={theme} compact={compact} />;
  return embedded ? <main data-traffic-embed className="absolute inset-x-0 top-0 flex justify-center">{card}</main> : card;
}
