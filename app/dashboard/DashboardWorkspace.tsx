'use client';

import { usePathname } from 'next/navigation';
import type { ReactNode } from 'react';
import DashboardView from './DashboardView';

export default function DashboardWorkspace({ children, clerkEnabled, apiOrigin }: { children: ReactNode; clerkEnabled: boolean; apiOrigin?: string }) {
  const pathname = usePathname();
  const shared = pathname === '/dashboard/home' || /^\/dashboard\/projects\/[^/]+(?:\/sharing|\/developers\/(?:installation|apis|api-keys|logs))?\/?$/.test(pathname);
  return <><div hidden={!shared}>{shared && <DashboardView clerkEnabled={clerkEnabled} mode="home" developerApiOrigin={apiOrigin} />}</div><div hidden={shared}>{children}</div></>;
}
