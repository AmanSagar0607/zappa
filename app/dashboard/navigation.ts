// Dashboard navigation model. Only sections that render real content are listed;
// sections without a backend API are marked unavailable and explain the gap.

import {
  Activity,
  Code2,
  FileText,
  Filter,
  Flag,
  LayoutDashboard,
  Megaphone,
  Plug,
  Settings,
  Share2,
  TrendingUp,
  Zap,
  type LucideIcon,
} from 'lucide-react';

export type AnalyticsSection =
  | 'overview'
  | 'acquisition'
  | 'campaigns'
  | 'goals'
  | 'funnels'
  | 'journeys'
  | 'pages'
  | 'events'
  | 'live'
  | 'revenue'
  | 'customers';

export type ProjectSection = 'installation' | 'integrations' | 'sharing' | 'settings';

export type Tab = 'analytics' | ProjectSection;

export type NavItem = {
  id: AnalyticsSection;
  label: string;
  icon: LucideIcon;
};

export const NAV_SECTIONS: NavItem[] = [
  { id: 'overview', label: 'Overview', icon: LayoutDashboard },
  { id: 'acquisition', label: 'Acquisition', icon: TrendingUp },
  { id: 'campaigns', label: 'Campaigns', icon: Megaphone },
  { id: 'goals', label: 'Goals', icon: Flag },
  { id: 'funnels', label: 'Funnels', icon: Filter },
  { id: 'pages', label: 'Pages', icon: FileText },
  { id: 'events', label: 'Events', icon: Zap },
  { id: 'live', label: 'Live activity', icon: Activity },
];

export type NavGroup = { label: string; items: NavItem[] };

// Grouping changes presentation only; every existing analytics destination remains intact.
export const NAV_GROUPS: NavGroup[] = [
  {
    label: 'Analytics',
    items: NAV_SECTIONS,
  },
];

export const PROJECT_NAV: ProjectSection[] = ['installation', 'integrations', 'sharing', 'settings'];

export const PROJECT_ICONS: Record<ProjectSection, LucideIcon> = {
  installation: Code2,
  integrations: Plug,
  settings: Settings,
  sharing: Share2,
};

export const ANALYTICS_SECTIONS = NAV_SECTIONS.map((item) => item.id);

/** Older bookmarks and in-page links from previous dashboard versions. */
export const LEGACY_HASHES: Record<string, AnalyticsSection> = {
  visitors: 'overview',
  referrers: 'acquisition',
  countries: 'overview',
};

export function isAnalyticsSection(value: string): value is AnalyticsSection {
  return (ANALYTICS_SECTIONS as readonly string[]).includes(value);
}
