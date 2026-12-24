'use client';

import type { ReactNode } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useClerk } from '@clerk/nextjs';
import { Activity, ArrowLeft, FolderOpen, LayoutDashboard, ShieldCheck, UsersRound } from 'lucide-react';
import DashboardHeader from '../dashboard/DashboardHeader';
import { HookSidebar } from '@/components/ui/hook-sidebar';
import { useTheme } from '../theme-provider';
import dashboard from '../dashboard/dashboard.module.css';
import home from '../dashboard/home-dashboard.module.css';
import s from './admin.module.css';

const navigation = [
  { label: 'Overview', href: '/admin', icon: <LayoutDashboard size={16} /> },
  { label: 'Users', href: '/admin/users', icon: <UsersRound size={16} /> },
  { label: 'Projects', href: '/admin/projects', icon: <FolderOpen size={16} /> },
  { label: 'System health', href: '/admin/system', icon: <Activity size={16} /> },
  { label: 'Launch settings', href: '/admin/launch', icon: <ShieldCheck size={16} /> },
];

/** Pure frame is also used by isolated visual checks; production layout verifies access. */
export function AdminFrame({ userId, children, onSignOut = () => undefined, activeSection }: { userId: string; children: ReactNode; onSignOut?: () => void; activeSection?: 'overview' | 'users' | 'projects' | 'system' }) {
  const pathname = usePathname();
  const { resolvedTheme, setTheme } = useTheme();
  const activePath = activeSection ? '/admin/' + activeSection : pathname;
  const active = activePath.startsWith('/admin/users') ? 1 : activePath.startsWith('/admin/projects') ? 2 : activePath.startsWith('/admin/system') ? 3 : activePath.startsWith('/admin/launch') ? 4 : 0;
  return <div className={`${dashboard.dashboard} ${home.homeDashboard} ${s.root}`}>
    <DashboardHeader login={userId} name="Administrator" dark={resolvedTheme === 'dark'} onTheme={() => setTheme(resolvedTheme === 'dark' ? 'light' : 'dark')} onSignOut={onSignOut} contentWidth={1100} />
    <div className={s.workspace}>
      <aside className={s.sidebar} aria-label="Platform administration"><p className={s.navHeading}><ShieldCheck size={15} aria-hidden="true" />Administration</p><HookSidebar label="Platform administration" items={navigation} value={active} /><Link className={s.backLink} href="/dashboard/home"><ArrowLeft size={14} aria-hidden="true" />Back to dashboard</Link><p className={s.readonly}>{pathname.startsWith('/admin/launch') ? <>Owner configuration<br />Public launch controls</> : <>Read-only access<br />Account and project totals</>}</p></aside>
      <main id="admin-main" className={s.main}>{children}</main>
    </div>
  </div>;
}

export default function AdminShell({ userId, children }: { userId: string; children: ReactNode }) {
  const { signOut } = useClerk();
  return <AdminFrame userId={userId} onSignOut={() => void signOut({ redirectUrl: '/' })}>{children}</AdminFrame>;
}
