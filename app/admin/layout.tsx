import type { ReactNode } from 'react';
import Link from 'next/link';
import { ShieldCheck } from 'lucide-react';
import AdminShell from './AdminShell';
import { getAdminAccess } from './server-access';
import s from './admin.module.css';
import dashboard from '../dashboard/dashboard.module.css';

export const metadata = { title: 'Administration · Zappa', robots: { index: false, follow: false } };
export const dynamic = 'force-dynamic';

export default async function AdminLayout({ children }: { children: ReactNode }) {
  const access = await getAdminAccess();
  if (access.status !== 200) return <main className={`${dashboard.dashboard} ${s.denied}`}><ShieldCheck size={28} aria-hidden="true" /><p className={s.eyebrow}>{access.status}</p><h1>{access.status === 403 ? 'Administrator access required' : access.status === 401 ? 'Sign in required' : 'Administration unavailable'}</h1><p>{access.detail}</p><Link href={access.status === 401 ? '/sign-in?redirect_url=%2Fadmin' : '/dashboard/home'}>{access.status === 401 ? 'Sign in' : 'Back to dashboard'}</Link></main>;
  return <AdminShell userId={access.id}>{children}</AdminShell>;
}
