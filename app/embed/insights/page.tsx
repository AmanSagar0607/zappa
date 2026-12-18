import InsightsCard from '../../share/InsightsCard';

export const metadata = { title: 'Insights · Zappa', robots: { index: false, follow: false }, referrer: 'no-referrer' as const };

export default async function EmbedInsights({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const query = await searchParams;
  const token = typeof query.token === 'string' ? query.token : '';
  const days = ['7', '30', '90'].includes(String(query.days)) ? Number(query.days) : 7;
  return <InsightsCard token={token} days={days} theme={query.theme === 'dark' || query.theme === 'system' ? query.theme : 'light'} compact={query.format === 'button'} demo={query.demo === '1'} embedded />;
}
