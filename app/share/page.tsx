import { redirect } from 'next/navigation';

export const metadata = { title: 'Share your insights · Zappa', description: 'Create an interactive analytics card for your website.' };

export default async function SharePage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const query = await searchParams;
  if (typeof query.projectId === 'string' && query.projectId) redirect(`/dashboard/projects/${encodeURIComponent(query.projectId)}/sharing`);
  redirect('/dashboard/home');
}
