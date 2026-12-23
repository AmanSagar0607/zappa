'use client';
import { Empty, EmptyHeader, EmptyMedia, EmptyTitle, EmptyDescription } from '@/components/ui/empty';


import Link from 'next/link';
import useSWR from 'swr';
import DataRegion from '../data-region';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter } from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import DeveloperApis from './developers/DeveloperApis';
import ApiKeysPage from './developers/api-keys/ApiKeysPage';
import ShareBuilder from '../share/ShareBuilder';
import { DEVELOPER_NAV, developerHref, developerRoute } from './developers/navigation';
import useOverviewReport from './useOverviewReport';
import { dateRange } from './reporting';
import { CountButton, CountBadge } from '@/components/examples/c-button-45';
import { AnimatePresence, motion, useReducedMotion } from 'motion/react';
import { Toggle } from '@/components/ui/toggle';
import { Spinner } from '@/components/ui/spinner';
import { ChartSkeleton, ProjectCardSkeleton, WorkspaceReportSkeleton } from './loading-ui';
import { Area, AreaChart, ResponsiveContainer, Tooltip } from 'recharts';
import { now } from 'timezone-date-utils';
import { Search } from '@/components/ui/search';
import { HookSidebar } from '@/components/ui/hook-sidebar';
import { ScrollArea } from '@/components/ui/scroll-area';
import { ScrollArea as ProjectScrollArea } from '@base-ui/react/scroll-area';
import '@/components/ui/search.css';
import { Suspense, useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { ArrowLeft, BarChart3, ChevronDown, ChevronRight, FolderOpen, Globe, Home, MoreHorizontal, PanelLeft, Plus, Share2, Star } from 'lucide-react';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger, DropdownMenuSub, DropdownMenuSubContent, DropdownMenuSubTrigger } from '@/components/ui/dropdown-menu';
import { ProjectDeleteDialog } from '@/components/ui/project-delete-dialog';
import DashboardHeader from './DashboardHeader';
import VerifiedBadge from './VerifiedBadge';
import ProjectIcon from './ProjectIcon';
import DomainsView from './DomainsView';
import { compareProjectPriority } from './project-order';
import { useInstallationEvidence } from './useInstallationEvidence';
import WebsiteSetupStepper from './WebsiteSetupStepper';
import { NAV_GROUPS, PROJECT_ICONS, PROJECT_NAV } from './navigation';
import DashboardView, { type Project } from './DashboardView';
import s from './dashboard.module.css';
import h from './home-dashboard.module.css';

type Props = {
  developerContext?: {projectId:string;section:string};
  developerApiOrigin?: string;
  setup: ReactNode;
  onExitSetup: () => void;
  user: { login: string; name?: string; imageUrl?: string } | null; projects: Project[]; busy: boolean; error: string; saving: boolean;
  name: string; domain: string; deleting: boolean; deleteTarget: Project | null; dark: boolean;
  onDomainVerified: (id: string, verified: boolean) => void;
  onRename?: (id: string, name: string) => Promise<void>;
  onFavourite: (id: string, favorite: boolean) => Promise<void>;
  setName: (value: string) => void; setDomain: (value: string) => void;
  onCreate: (event: FormEvent<HTMLFormElement>) => void; onRetry: () => void; onSignOut: () => void;
  onTheme: () => void; onDelete: (project: Project | null) => void; onConfirmDelete: () => void;
};

type TrafficPoint = { date: string; visitors: number; events: number };
type CardTraffic = { series: TrafficPoint[]; metrics: { visitors: number; events: number }; last_event_at?: string | null };

function ProjectActivity({ project, timestamp, onVerify }: { project: Project; timestamp: string | null; onVerify: () => void }) {
  const installed = useInstallationEvidence(project.id, project.verified === false && !project.last_event_at);
  const partial = project.verified === false && (installed || Boolean(project.last_event_at) || Boolean(timestamp));
  const [clock, setClock] = useState(() => Date.now());
  useEffect(() => {
    const interval = window.setInterval(() => setClock(Date.now()), 15_000);
    return () => window.clearInterval(interval);
  }, []);
  const age = timestamp ? Math.max(clock, Date.now()) - new Date(timestamp).getTime() : Infinity;
  const receiving = Number.isFinite(age) && age >= -5000 && age < 120_000;
  const lastEvent = project.last_event_at ? new Date(project.last_event_at).getTime() : 0;
  const recent = lastEvent > 0 && clock - lastEvent < 7 * 864e5;
  const status = project.verified === false ? 'attention' : receiving ? 'live' : recent ? 'active' : 'quiet';
  const label = partial ? 'Partly verified' : project.verified === false ? 'Verification required' : receiving ? 'Receiving events' : recent ? 'Recent activity' : 'No recent events';
  if (project.verified === false) return <button type="button" className={`${h.statusPill} ${h.statusAction}`} data-status="attention" id={`project-status-${project.id}`} title={partial ? 'Tracker found. Domain ownership verification is pending.' : 'Verify domain ownership'} onClick={onVerify}>{label}{partial && <span> · Domain verification pending</span>}</button>;
  return <span
    id={`project-status-${project.id}`}
    className={h.statusPill}
    data-status={status}
    title={receiving ? 'Event received in the last 2 minutes. Updated as live events arrive.' : undefined}
  >
    {receiving && <span className={h.liveDot} aria-hidden="true" />}
    {label}
  </span>;
}
const maxSummaryRequests = 4;
let activeSummaryRequests = 0;
const pendingSummaries: Array<() => void> = [];

async function fetchCardTraffic(url: string, canFetch: () => boolean): Promise<CardTraffic> {
  if (activeSummaryRequests >= maxSummaryRequests) {
    await new Promise<void>(resolve => pendingSummaries.push(resolve));
  } else {
    activeSummaryRequests++;
  }
  try {
    if (!canFetch()) throw new DOMException('Summary is no longer visible', 'AbortError');
    const response = await fetch(url, { credentials: 'same-origin', cache: 'no-store', signal: AbortSignal.timeout(15_000) });
    if (!response.ok) throw new Error('Summary unavailable');
    const data: CardTraffic = await response.json();
    if (!Array.isArray(data.series) || !data.metrics) throw new Error('Invalid summary');
    return data;
  } finally {
    const next = pendingSummaries.shift();
    if (next) next();
    else activeSummaryRequests--;
  }
}

function ProjectTraffic({ projectId, onActivity }: { projectId: string; onActivity: (id: string, timestamp: string | null) => void }) {
  const chartRef = useRef<HTMLDivElement>(null);
  const inViewport = useRef(false);
  const [visible, setVisible] = useState(false);
  const [pageVisible, setPageVisible] = useState(false);
  const canFetch = useCallback(() => !document.hidden && inViewport.current && Boolean(chartRef.current?.isConnected), []);
  const today = now('Asia/Kolkata');
  const params = new URLSearchParams({
    days: '7',
    end: today.format('YYYY-MM-DD'),
    start: today.clone().subtract(6, 'days').format('YYYY-MM-DD'),
    timezone: 'Asia/Kolkata',
  });
  const key = `/api/projects/${encodeURIComponent(projectId)}/summary?${params}`;
  const lastRequest = useRef(0);
  const fetchSummary = useCallback((url: string) => {
    lastRequest.current = Date.now();
    return fetchCardTraffic(url, canFetch);
  }, [canFetch]);
  const { data } = useSWR<CardTraffic>(key, null);
  const { error, isLoading, isValidating, mutate } = useSWR<CardTraffic>(visible && pageVisible ? key : null, fetchSummary, {
    dedupingInterval: 30_000,
    focusThrottleInterval: 30_000,
    revalidateOnFocus: false,
    shouldRetryOnError: error => error?.name !== 'AbortError',
    refreshInterval: visible ? 60_000 : 0,
  });

  useEffect(() => {
    const sync = () => setPageVisible(!document.hidden);
    sync();
    document.addEventListener('visibilitychange', sync);
    return () => document.removeEventListener('visibilitychange', sync);
  }, []);

  useEffect(() => {
    if (data) onActivity(projectId, data.last_event_at ?? null);
  }, [data, projectId, onActivity]);

  useEffect(() => {
    if (!('IntersectionObserver' in window) || !chartRef.current) {
      inViewport.current = true;
      setVisible(true);
      return;
    }
    const observer = new IntersectionObserver(([entry]) => {
      inViewport.current = entry.isIntersecting;
      setVisible(entry.isIntersecting);
    });
    observer.observe(chartRef.current);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!visible) return;
    let stream: EventSource | undefined;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const sync = () => {
      stream?.close();
      clearTimeout(timer);
      if (document.hidden) return;
      stream = new EventSource(`/api/events/stream?projectId=${encodeURIComponent(projectId)}`, { withCredentials: true });
      stream.addEventListener('analytics-event', () => {
        clearTimeout(timer);
        const wait = Math.max(150, 30_000 - (Date.now() - lastRequest.current));
        timer = setTimeout(() => {
          if (!document.hidden && Date.now() - lastRequest.current >= 30_000) void mutate();
        }, wait);
      });
    };
    sync();
    document.addEventListener('visibilitychange', sync);
    return () => {
      stream?.close();
      clearTimeout(timer);
      document.removeEventListener('visibilitychange', sync);
    };
  }, [visible, projectId, mutate]);
  const points = data?.series ?? [];
  const max = Math.max(0, ...points.map((point) => point.visitors));
  const description = points.map((point) => `${point.date}: ${point.visitors} visitors`).join(', ');
  return <div ref={chartRef} className={h.trafficChart}>
    <span id={`project-traffic-${projectId}`} className={h.visuallyHidden}>{!data ? (error ? 'Traffic unavailable.' : 'Loading traffic.') : `${data.metrics.visitors} visitors and ${data.metrics.events} events in the last 7 IST calendar days. ${description}. ${error ? 'The latest refresh failed.' : 'Updates as live events arrive while visible.'}`}</span>
    <div className={h.trafficHead}><span>Visitors <small>· last 7 days IST</small></span></div>
    <DataRegion hasData={!!data} loading={isLoading} refreshing={isValidating} error={error ? 'Could not update traffic.' : undefined} retry={() => void mutate()} skeleton={<ChartSkeleton compact />}>
    {!data ? null : points.length === 0 || max === 0 ? <Empty className={h.emptyTraffic}><EmptyHeader><EmptyMedia variant="icon"><BarChart3 aria-hidden="true" /></EmptyMedia><EmptyTitle>No visitors yet</EmptyTitle><EmptyDescription>Visits will appear here once your tracker receives events.</EmptyDescription></EmptyHeader></Empty> : <>
      <div className={h.projectArea} role="img" aria-label={`Daily visitors, IST. ${description}`}>
        <div className={h.projectMetric}><strong>{data.metrics.visitors.toLocaleString()}</strong><span>visitors this week</span></div>
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={points} margin={{ top: 30, right: 0, bottom: 0, left: 0 }}>
            <defs>
              <linearGradient id={`project-fill-${projectId}`} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="#00b889" stopOpacity={0.28} />
                <stop offset="100%" stopColor="#00b889" stopOpacity={0.02} />
              </linearGradient>
            </defs>
            <Tooltip cursor={false} position={{ y: 24 }} content={({ active, payload }) => {
              const point = payload?.[0]?.payload as TrafficPoint | undefined;
              return active && point ? <div className={h.projectTooltip}><strong>{point.visitors.toLocaleString()} visitors</strong><span>{point.date} · IST</span></div> : null;
            }} />
            <Area type="monotone" dataKey="visitors" stroke="#00b889" strokeWidth={2} fill={`url(#project-fill-${projectId})`} dot={false} activeDot={{ r: 5, fill: '#00b889', stroke: '#fff', strokeWidth: 3 }} isAnimationActive={false} />
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </>}
    {data && <div className={h.chartTotal}><strong>{data.metrics.visitors.toLocaleString()}</strong> visitors <span>·</span> <strong>{data.metrics.events.toLocaleString()}</strong> events</div>}
    </DataRegion>
  </div>;
}

type SidebarPanel = 'main' | 'projects' | 'analytics' | 'domains' | 'developers';

function HomeDashboardContent({ developerContext, developerApiOrigin, setup, onExitSetup, user, projects, busy, error, saving, name, domain, deleting, deleteTarget, dark, setName, setDomain, onDomainVerified, onRename, onFavourite, onCreate, onRetry, onSignOut, onTheme, onDelete, onConfirmDelete }: Props) {
  const [renameTarget, setRenameTarget] = useState<Project | null>(null);
  const [renameName, setRenameName] = useState("");
  const [renameBusy, setRenameBusy] = useState(false);
  const [renameError, setRenameError] = useState("");
  const [projectQuery, setProjectQuery] = useState("");
  const [analyticsCollapsed, setAnalyticsCollapsed] = useState(false);
  const [sitesCollapsed, setSitesCollapsed] = useState(false);
  const [showAllSites, setShowAllSites] = useState(false);
  const [sitesMenuOpen, setSitesMenuOpen] = useState(false);
  const orderedProjects = [...projects].sort(compareProjectPriority);
  const visibleProjects = orderedProjects.filter(item => `${item.name} ${item.domain}`.toLowerCase().includes(projectQuery.trim().toLowerCase()));
  const [expandedProject, setExpandedProject] = useState<string | null>(null);
  const reduceMotion = useReducedMotion();
  const toggleProject = (id: string) => {
    setExpandedProject((current) => current === id ? null : id);
    if (expandedProject === id) document.getElementById(`project-toggle-${id}`)?.focus();
  };
  const [favoriteBusy, setFavoriteBusy] = useState<string | null>(null);
  const [favoriteError, setFavoriteError] = useState('');
  async function toggleFavourite(project: Project, favorite: boolean) {
    setFavoriteBusy(project.id);
    setFavoriteError('');
    try {
      await onFavourite(project.id, favorite);
    } catch (error) {
      setFavoriteError(error instanceof Error ? error.message : 'Could not save favourite. Try again.');
    } finally {
      setFavoriteBusy(null);
    }
  }
  const [activity, setActivity] = useState<Record<string, string | null>>({});
  const onActivity = useCallback((id: string, timestamp: string | null) => {
    setActivity((current) => current[id] === timestamp ? current : { ...current, [id]: timestamp });
  }, []);
  const pathname = usePathname();
  const router = useRouter();
  const searchParams = useSearchParams();
  const routeQuery = searchParams.toString();
  const developer = developerContext || developerRoute(pathname);
  const sharingRoute = pathname.match(/^\/dashboard\/projects\/([^/]+)\/sharing\/?$/);
  const routeProject = developer?.projectId || (sharingRoute ? decodeURIComponent(sharingRoute[1]) : '') || decodeURIComponent(pathname.match(/^\/dashboard\/projects\/([^/]+)\/?$/)?.[1] || '');
  const routeSection = developer?.section || (sharingRoute ? 'sharing' : '');
  const [activeSection, setActiveSection] = useState('overview');
  useEffect(() => {
    const syncSection = () => setActiveSection(routeSection || window.location.hash.slice(1) || 'overview');
    syncSection();
    window.addEventListener('hashchange', syncSection);
    return () => window.removeEventListener('hashchange', syncSection);
  }, [routeSection]);
  const [addOpen, setAddOpen] = useState(false);
  const [sidebarProjectId, setSidebarProjectId] = useState(routeProject);
  const [routeReady, setRouteReady] = useState(false);
  useEffect(() => {
    const syncProject = () => {
      setSidebarProjectId(routeProject || new URLSearchParams(window.location.search).get('projectId') || '');
      setActiveSection(routeSection || window.location.hash.slice(1) || 'overview');
      setAddOpen(new URLSearchParams(window.location.search).get('new')==='1');
      setRouteReady(true);
    };
    syncProject();
    window.addEventListener('popstate', syncProject);
    return () => window.removeEventListener('popstate', syncProject);
  }, [routeProject, routeSection, routeQuery]);
  const [developerRange] = useState(() => dateRange('30'));
  const collectorState = useOverviewReport({projectId:routeProject || sidebarProjectId,range:developerRange,model:'first_touch',conversionEvent:'',refresh:0,enabled:!!user && !!routeProject && ['apis','installation','logs','api-keys'].includes(routeSection)});
  const sidebarProject = projects.find((item) => item.id === sidebarProjectId);
  const showDomains = activeSection === 'domains' && !addOpen && !setup;
  const showDashboard = Boolean(sidebarProject && !addOpen && !setup);
  const openProject = (project: Project, section = 'overview') => {
    if (developer || sharingRoute) { router.push(`/dashboard/home?projectId=${encodeURIComponent(project.id)}#${section}`); return; }
    onExitSetup();
    const url = new URL(window.location.href);
    url.searchParams.set('projectId', project.id);
    url.hash = section;
    window.history.pushState(null, '', `${url.pathname}${url.search}${url.hash}`);
    setSidebarProjectId(project.id);
    setActiveSection(section);
    setAddOpen(false);

    window.dispatchEvent(new HashChangeEvent('hashchange'));
  };
  useEffect(()=>{if(!developer&&sidebarProjectId&&activeSection==='installation')router.replace(developerHref(sidebarProjectId,'installation'));},[activeSection,sidebarProjectId,developer,router]);
  const showProjects = () => {
    if (developer || sharingRoute) { router.push('/dashboard/home'); return; }
    onExitSetup();
    const url = new URL(window.location.href);
    url.searchParams.delete('projectId');
    url.searchParams.delete('new');
    url.hash = '';
    window.history.pushState(null, '', `${url.pathname}${url.search}`);
    setSidebarProjectId('');
    setActiveSection('overview');
    setAddOpen(false);

  };
  const showDomainsList = () => {
    if (developer || sharingRoute) { router.push('/dashboard/home#domains'); return; }
    onExitSetup();
    const url = new URL(window.location.href);
    url.searchParams.delete('projectId');
    url.searchParams.delete('new');
    url.hash = 'domains';
    window.history.pushState(null, '', `${url.pathname}${url.search}${url.hash}`);
    setSidebarProjectId(''); setActiveSection('domains'); setAddOpen(false);
  };
  const openCreate = () => { if(developer || sharingRoute){router.push('/dashboard/home?new=1');return;} onExitSetup(); setAddOpen(true);  window.setTimeout(() => document.getElementById('home-project-name')?.focus(), 0); };

  return (
    <div className={`${s.dashboard} ${h.homeDashboard}`}>
      <a className={s.skip} href="#home-main">Skip to content</a>
      <div className={h.workspace}>
        <DashboardHeader developerProjects={orderedProjects} activeProjectId={sidebarProjectId} contentWidth={736} login={user?.login} name={user?.name} imageUrl={user?.imageUrl} onAddWebsite={openCreate} dark={dark} onHome={showProjects} onTheme={onTheme} onSignOut={onSignOut} navigation={<>
          <DropdownMenuItem onSelect={showProjects}><Home aria-hidden="true" />Sites</DropdownMenuItem>
          <DropdownMenuItem onSelect={showDomainsList}><Globe aria-hidden="true" />Domains</DropdownMenuItem>
        </>} />
        <main id="home-main" className={h.main}>
          {!busy && !sidebarProjectId && !showDomains && !addOpen && !setup && orderedProjects.length > 0 && <aside className={h.analyticsRail} data-collapsed={sitesCollapsed}>
            <button type="button" className={h.analyticsToggle} onClick={() => setSitesCollapsed(value => !value)} aria-expanded={!sitesCollapsed} aria-controls="sites-navigation" aria-label={sitesCollapsed ? 'Expand sites navigation' : 'Collapse sites navigation'} title={sitesCollapsed ? 'Expand navigation' : 'Collapse navigation'}><PanelLeft size={18} aria-hidden="true" /></button>
            <div className={h.analyticsContent} inert={sitesCollapsed} id="sites-navigation"><div><ScrollArea className={`${h.sidebarScrollArea} ${h.sitesScrollArea}`} type="hover" scrollHideDelay={600}><HookSidebar label="Sites" items={(showAllSites ? orderedProjects : orderedProjects.slice(0, 6)).map(project => ({ label: project.name, icon: <span className={h.sidebarSiteIcon}><ProjectIcon project={project} /></span>, href: `/dashboard/home?projectId=${encodeURIComponent(project.id)}#overview` }))} value={Math.max(0, orderedProjects.findIndex(project => project.id === expandedProject))} onChange={index => { const project = orderedProjects[index]; if (project) openProject(project); }} color="var(--foreground)" /></ScrollArea>{orderedProjects.length > 6 && <button type="button" className={h.seeMoreSites} aria-expanded={showAllSites} onClick={() => setShowAllSites(value => !value)}>{showAllSites ? "See less" : `See more (${orderedProjects.length - 6})`}<ChevronDown size={14} aria-hidden="true" style={{ transform: showAllSites ? "rotate(180deg)" : undefined }} /></button>}</div></div>
          </aside>}
          {showDashboard && sidebarProject && <aside className={h.analyticsRail} data-collapsed={analyticsCollapsed}><button type="button" className={h.analyticsToggle} onClick={() => setAnalyticsCollapsed(value => !value)} aria-expanded={!analyticsCollapsed} aria-controls="project-analytics-navigation" aria-label={analyticsCollapsed ? "Expand analytics navigation" : "Collapse analytics navigation"} title={analyticsCollapsed ? "Expand navigation" : "Collapse navigation"}><PanelLeft size={18} aria-hidden="true" /></button><div className={h.analyticsContent} inert={analyticsCollapsed} id="project-analytics-navigation"><div><ScrollArea className={h.sidebarScrollArea} type="hover" scrollHideDelay={600}><HookSidebar label="Analytics" items={NAV_GROUPS.flatMap(group => group.items).map(({ id, label, icon: Icon }) => ({ label, icon: id === "live" ? <span className={h.liveNavDot} /> : <Icon size={16} className={h.analyticsNavIcon} /> }))} value={NAV_GROUPS.flatMap(group => group.items).findIndex(item => item.id === (routeSection || activeSection))} onChange={index => { const item = NAV_GROUPS.flatMap(group => group.items)[index]; if (item) openProject(sidebarProject, item.id); }} color="var(--foreground)" /></ScrollArea></div></div></aside>}
          {busy && (!routeReady || routeProject || sidebarProjectId || showDomains || addOpen) ? <WorkspaceReportSkeleton section={!routeReady ? (routeProject ? routeSection || 'overview' : 'pending') : addOpen ? 'create' : showDomains ? 'domains' : routeSection || activeSection} /> : busy ? <div className={`${h.columns} ${h.withProjects}`}><section className={h.projects} aria-label="Projects"><div className={h.projectsHead}><h2>{showDomains ? 'Domains' : 'Projects'}{projects.length > 0 && <CountBadge count={projects.length} className={h.projectCount} />}</h2></div><div className={h.cards} role="status" aria-busy="true"><span className="sr-only">Loading projects…</span>{Array.from({ length: projects.length || 4 }, (_, item) => <ProjectCardSkeleton key={item} />)}</div></section></div> : error && !user ? <div className={h.error} role="alert"><p>{error}</p><CountButton type="button" onClick={onRetry}>Retry</CountButton></div> : sidebarProjectId && !sidebarProject && !addOpen && !setup ? <div className={h.error} role="alert"><p>Project not found or you do not have access.</p><button type="button" onClick={showProjects}>Back to projects</button></div> : showDomains ? <DomainsView projects={projects} selected={sidebarProject ?? null} onOpen={item => openProject(item, 'domains')} onAll={showDomainsList} onAdd={openCreate} onVerified={onDomainVerified} /> : showDashboard && sidebarProject ? <div className={h.embedded} data-project-sharing={routeSection === 'sharing' || undefined}>{routeSection==='sharing'?<ShareBuilder key={sidebarProject.id} projectId={sidebarProject.id} projectName={sidebarProject.name} projectDomain={sidebarProject.domain}/>:routeSection==='api-keys'?<ApiKeysPage key={sidebarProject.id} project={sidebarProject} configured={collectorState.report?.ai_traffic.crawler_key_configured}/>:routeSection==='apis'||routeSection==='logs'?<DeveloperApis key={sidebarProject.id} project={sidebarProject} state={collectorState} apiOrigin={developerApiOrigin} logs={routeSection==='logs'} start={developerRange!.start} end={developerRange!.end}/>:<DashboardView key={sidebarProject.id} clerkEnabled projectId={sidebarProject.id} mode="embedded" initialTab={routeSection==='installation'?'installation':undefined}/>}</div> : <div className={`${h.columns} ${projects.length ? h.withProjects : ''}`}>
            {(!projects.length || addOpen || setup) && <div className={h.setupFlow}><Button type="button" variant="outline" className={h.setupBack} onClick={showProjects}><ArrowLeft size={16} aria-hidden="true" />Back to dashboard</Button><div className={h.setup}>
              <Empty className={h.welcome}><EmptyHeader><EmptyMedia variant="icon"><Globe aria-hidden="true" /></EmptyMedia><EmptyTitle><h1>{projects.length ? "Add another website" : "No projects yet"}</h1></EmptyTitle><EmptyDescription>{projects.length ? "Create another project to measure a new website." : "Create your first project below, then install the tracker to see your visitors."}</EmptyDescription></EmptyHeader></Empty>
              {!setup && error && <div className={h.error} role="alert">{error}</div>}
              {setup ?? <WebsiteSetupStepper value={1}><section className={h.createWebsitePanel}><h2>Add your website</h2><p>Enter the name and address of the site you want to measure.</p><form onSubmit={onCreate} className={h.form}><label>Project name<input id="home-project-name" required maxLength={100} value={name} onChange={(event) => setName(event.target.value)} placeholder="My website" /></label><label>Domain<input required maxLength={2048} value={domain} onChange={(event) => setDomain(event.target.value)} placeholder="app.example.com or https://app.example.com" autoCapitalize="none" /></label><CountButton variant="default" className={h.primary} type="submit" disabled={saving}>{saving ? <><Spinner aria-hidden="true" />Creating…</> : "Create project →"}</CountButton></form></section></WebsiteSetupStepper>}
              <div className={h.setupFooter}><Button type="button" variant="outline" className={h.skipSetup} onClick={showProjects}>Skip setup</Button><p>Zappa is built in the open. Follow along on <a href="https://github.com/AmanSagar0607/Zappa">GitHub</a>.</p></div>
            </div></div>}
            {projects.length > 0 && !addOpen && !setup && <ProjectScrollArea.Root className={h.projectsScroll}><ProjectScrollArea.Viewport className={h.projectsViewport}><ProjectScrollArea.Content><aside className={h.projects} aria-label="Projects"><div className={h.projectsHead}><h2>Projects <CountBadge count={projects.length} className={h.projectCount} /></h2><div className={h.projectActions}><Search width={200} give={0} onValueChange={setProjectQuery} /><CountButton type="button" className={h.addSiteButton} onClick={openCreate}><Plus size={16} aria-hidden="true" />Add site</CountButton></div></div>{projectQuery && !visibleProjects.length && <p role="status">No projects match your search.</p>}{favoriteError && <p className={h.error} role="alert">{favoriteError}</p>}<div className={h.cards}>{visibleProjects.map((item) => { return <motion.div layout="position" transition={{ duration: reduceMotion ? 0 : .28 }} className={h.cardWrap} key={item.id}><div className={h.card} onClick={(event) => { if (!(event.target as HTMLElement).closest("button, a, [role=menuitem]")) toggleProject(item.id); }}><div className={h.cardHead}><ProjectIcon project={item} /><span className={h.cardName}><strong>{item.name}{item.is_favorite && <Star className={h.favoriteStar} aria-label="Favourite project" />}</strong><small>{item.domain} {item.verified === true && <VerifiedBadge />}</small></span><button type="button" id={`project-toggle-${item.id}`} className={h.cardReveal} onClick={() => toggleProject(item.id)} aria-label={(expandedProject === item.id ? "Hide details for " : "Show details for ") + item.name} aria-expanded={expandedProject === item.id} aria-controls={`project-details-${item.id}`}><ChevronDown aria-hidden="true" /></button></div><ProjectTraffic projectId={item.id} onActivity={onActivity} /><div className={h.cardFoot}><ProjectActivity project={item} timestamp={activity[item.id] ?? null} onVerify={() => openProject(item, 'domains')} /><span>{item.retention_days}d retention</span></div><AnimatePresence initial={false}>{expandedProject === item.id && <motion.div id={`project-details-${item.id}`} className={h.revealPanel} initial={{ height: 0, opacity: 0, rotateX: reduceMotion ? 0 : -35 }} animate={{ height: "auto", opacity: 1, rotateX: 0 }} exit={{ height: 0, opacity: 0 }} transition={{ duration: reduceMotion ? 0 : .28 }}><div className={h.revealContent}><dl><div><dt>Website</dt><dd>{item.domain}</dd></div><div><dt>Domain ownership</dt><dd>{item.verified ? "Verified" : "Verification required"}</dd></div><div><dt>Data retention</dt><dd>{item.retention_days} days</dd></div><div><dt>Last event</dt><dd>{item.last_event_at ? new Date(item.last_event_at).toLocaleString() : "No events yet"}</dd></div></dl><div className={h.revealActions}><CountButton type="button" variant="default" className={h.primary} onClick={() => openProject(item)}>View insights <ChevronRight size={14} aria-hidden="true" /></CountButton></div></div></motion.div>}</AnimatePresence></div><DropdownMenu><DropdownMenuTrigger asChild><button className={h.cardMenu} aria-label={`More options for ${item.name}`}><MoreHorizontal /></button></DropdownMenuTrigger><DropdownMenuContent align="end" className={h.projectMenu}><DropdownMenuItem asChild disabled={favoriteBusy !== null} onSelect={(event) => event.preventDefault()}><Toggle className={h.favoriteToggle} disabled={favoriteBusy !== null} pressed={Boolean(item.is_favorite)} onPressedChange={(pressed) => void toggleFavourite(item, pressed)} aria-label={item.is_favorite ? "Remove from favourites" : "Add to favourite"}>{favoriteBusy === item.id ? <Spinner aria-hidden="true" /> : <Star aria-hidden="true" fill={item.is_favorite ? "currentColor" : "none"} />}{item.is_favorite ? "Remove from favourites" : "Add to favourite"}</Toggle></DropdownMenuItem><DropdownMenuSeparator /><DropdownMenuItem onSelect={() => openProject(item)}>Open dashboard</DropdownMenuItem><DropdownMenuItem asChild><Link href={`/dashboard/projects/${encodeURIComponent(item.id)}/sharing`}><Share2 aria-hidden="true" />Share insights</Link></DropdownMenuItem><DropdownMenuItem onSelect={() => { setRenameTarget(item); setRenameName(item.name); setRenameError(""); }}>Rename project</DropdownMenuItem><DropdownMenuItem onSelect={() => openProject(item, "settings")}>Project settings</DropdownMenuItem><DropdownMenuItem onSelect={() => openProject(item, "events")}>Recent activity</DropdownMenuItem><DropdownMenuSeparator /><DropdownMenuItem variant="destructive" onSelect={() => onDelete(item)}>Delete project</DropdownMenuItem></DropdownMenuContent></DropdownMenu></motion.div>; })}<button type="button" className={h.addWebsiteCard} onClick={openCreate}><span className={h.addWebsiteIcon}><Plus aria-hidden="true" /></span><strong>Add website</strong><span>Create a project for another site</span></button></div></aside></ProjectScrollArea.Content></ProjectScrollArea.Viewport><ProjectScrollArea.Scrollbar className={h.projectsScrollbar}><ProjectScrollArea.Thumb className={h.projectsScrollThumb} /></ProjectScrollArea.Scrollbar></ProjectScrollArea.Root>}
          </div>}
        </main>
      </div>
      <Dialog open={!!renameTarget} onOpenChange={open => { if (!open && !renameBusy) setRenameTarget(null); }}><DialogContent className="rename-project-dialog"><DialogHeader><DialogTitle>Rename project</DialogTitle><DialogDescription>Choose a new name for this project.</DialogDescription></DialogHeader><form onSubmit={async event => { event.preventDefault(); if (!renameTarget || !renameName.trim() || !onRename || renameBusy) return; setRenameBusy(true); setRenameError(""); try { await onRename(renameTarget.id, renameName.trim()); setRenameTarget(null); } catch (error) { setRenameError(error instanceof Error ? error.message : "Could not rename project."); } finally { setRenameBusy(false); } }}><label className="grid gap-2 text-sm">Project name<input autoFocus required maxLength={100} value={renameName} onChange={event => setRenameName(event.target.value)} disabled={renameBusy} className="rounded-lg border border-border bg-background px-3 py-2 text-foreground" /></label>{renameError && <p role="alert" className="mt-3 text-sm text-destructive">{renameError}</p>}<DialogFooter className="mt-5"><Button type="button" variant="outline" disabled={renameBusy} onClick={() => setRenameTarget(null)}>Cancel</Button><Button type="submit" disabled={renameBusy || !renameName.trim() || renameName.trim() === renameTarget?.name}>{renameBusy ? "Saving…" : "Save name"}</Button></DialogFooter></form></DialogContent></Dialog>
      <ProjectDeleteDialog name={deleteTarget?.name ?? null} busy={deleting} error={error} onCancel={() => onDelete(null)} onConfirm={onConfirmDelete} />
    </div>
  );
}

export default function HomeDashboard(props: Props) {
  return <Suspense fallback={<WorkspaceReportSkeleton section="pending" />}><HomeDashboardContent {...props} /></Suspense>;
}
