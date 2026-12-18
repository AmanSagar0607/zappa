import ShareBuilder from './ShareBuilder';

export const metadata = { title: 'Share your insights · Zappa', description: 'Create an interactive analytics card for your website.' };

export default async function SharePage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const query = await searchParams;
  return <ShareBuilder projectId={typeof query.projectId === 'string' ? query.projectId : ''} />;
}
