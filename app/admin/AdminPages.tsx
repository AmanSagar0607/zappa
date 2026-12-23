'use client';

import Link from 'next/link';
import { useEffect, useId, useState, type FormEvent } from 'react';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { Activity, ArrowDown, ArrowUp, Check, ChevronLeft, ChevronRight, Download, FolderOpen, Search, ShieldCheck, UsersRound } from 'lucide-react';
import { Area, AreaChart, CartesianGrid, XAxis, YAxis } from 'recharts';
import { ChartContainer, ChartTooltip, ChartTooltipContent } from '@/components/ui/chart';
import { Button } from '@/components/ui/button';
import { Table, TableBody, TableCaption, TableCell, TableEmptyRow, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import type { AdminData, AdminProject, AdminSection, AdminUser, Overview, PageResult, SystemHealth, UserDetail } from './types';
import s from './admin.module.css';

const number = (value: number | null | undefined) => value == null ? '—' : value.toLocaleString('en-US');
const date = (value: string | null | undefined) => value ? new Date(value).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' }) : '—';
const time = (value: string | null | undefined) => value ? new Date(value).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZone: 'UTC' }) + ' UTC' : 'Not recorded';
const methodLabel = (value: string | null) => value ? ({ oauth_google: 'Google', oauth_github: 'GitHub', password: 'Password', passkey: 'Passkey' }[value] || value.replace(/^oauth_/, '').replaceAll('_', ' ')) : 'Unknown';
const titles: Record<AdminSection, [string, string]> = {
  overview: ['Platform overview', 'Registrations and aggregate usage across Zappa.'],
  users: ['Users', 'Registered accounts and their use of Zappa.'],
  user: ['User details', 'Account profile, projects, and aggregate usage.'],
  projects: ['Projects', 'Websites connected to Zappa and their retained event volume.'],
  system: ['System health', 'Current service state and the operational data already available.'],
};

export function AdminLoading() { return <div className={s.loading} role="status" aria-label="Loading administration"><span className={s.loadingHeading} /><span className={s.loadingRow} /><span className={s.loadingRow} /><span className={s.loadingTable} /><p>Loading administration…</p></div>; }

export function AdminError({ message, retry }: { message: string; retry?: () => void }) { return <div className={s.notice} role="alert"><ShieldCheck size={18} aria-hidden="true" /><div><strong>Unable to load this page</strong><p>{message}</p>{retry && <Button variant="outline" size="sm" onClick={retry}>Try again</Button>}</div></div>; }

type ViewProps = { section: AdminSection; data: AdminData; query?: URLSearchParams; onQueryChange?: (changes: Record<string, string>) => void };

/** Authorized data only. Production pages always sit beneath the server access gate. */
export function AdminPageView({ section, data, query = new URLSearchParams(), onQueryChange = () => undefined }: ViewProps) {
  return <>
    <header className={s.pageHead}><div><p className={s.eyebrow}>Administration</p><h1>{titles[section][0]}</h1><p>{titles[section][1]}</p></div><span className={s.readonlyBadge}><ShieldCheck size={13} aria-hidden="true" />Read only</span></header>
    {section === 'overview' ? <OverviewPage report={data as Overview} /> : section === 'users' ? <UsersPage result={data as PageResult<AdminUser>} query={query} change={onQueryChange} /> : section === 'user' ? <UserPage detail={data as UserDetail} change={onQueryChange} /> : section === 'projects' ? <ProjectsPage result={data as PageResult<AdminProject>} query={query} change={onQueryChange} /> : <SystemPage report={data as SystemHealth} />}
  </>;
}

export default function AdminDataPage({ section, userId }: { section: AdminSection; userId?: string }) {
  const searchParams = useSearchParams();
  const pathname = usePathname();
  const router = useRouter();
  const queryText = searchParams.toString();
  const endpoint = section === 'user' ? `users/${encodeURIComponent(userId || '')}` : section;
  const resource = `/api/admin/${endpoint}${queryText ? '?' + queryText : ''}`;
  const [request, setRequest] = useState<{ resource: string; data?: AdminData; error?: string }>();
  const [reload, setReload] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setRequest({ resource });
    void fetch(resource, { cache: 'no-store', credentials: 'same-origin', signal: controller.signal })
      .then(async response => {
        if (!response.ok) {
          if (response.status === 403) throw new Error('This account does not have platform administrator access.');
          if (response.status === 401) throw new Error('Your session has expired. Sign in again to continue.');
          const body = await response.json().catch(() => null);
          throw new Error(typeof body?.detail === 'string' ? body.detail : 'The administration service is temporarily unavailable.');
        }
        return response.json() as Promise<AdminData>;
      }).then(data => { if (!controller.signal.aborted) setRequest({ resource, data }); })
      .catch(cause => { if (!controller.signal.aborted) setRequest({ resource, error: cause instanceof Error ? cause.message : 'The administration service is temporarily unavailable.' }); });
    return () => controller.abort();
  }, [resource, reload]);
  const current = request?.resource === resource ? request : undefined;
  const change = (changes: Record<string, string>) => {
    const next = new URLSearchParams(queryText);
    for (const [key, value] of Object.entries(changes)) { if (value && value !== 'all') next.set(key, value); else next.delete(key); }
    if (!('page' in changes)) next.delete('page');
    router.replace(`${pathname}${next.size ? '?' + next : ''}`, { scroll: false });
  };
  if (current?.error) return <AdminError message={current.error} retry={() => setReload(value => value + 1)} />;
  if (!current?.data) return <AdminLoading />;
  return <AdminPageView section={section} data={current.data} query={new URLSearchParams(queryText)} onQueryChange={change} />;
}

function Metric({ label, value, description }: { label: string; value: number | null; description?: string }) { return <div className={s.metric}><dt>{label}</dt><dd>{number(value)}</dd>{description && <p>{description}</p>}</div>; }

function OverviewPage({ report }: { report: Overview }) {
  const sync = report.identity_sync;
  return <>
    <div className={s.syncLine} role="status"><span className={s.statusDot} data-ready={sync.status === 'ready'} /><span>{sync.status === 'ready' ? 'Clerk users reconciled' : 'User directory ' + sync.status}</span><span className={s.muted}>{sync.last_synced_at ? 'Synced ' + time(sync.last_synced_at) : 'Initial synchronization has not completed'}</span></div>
    {sync.status !== 'ready' && <div className={s.notice}><UsersRound size={17} aria-hidden="true" /><div><strong>Registration figures need a complete Clerk sync</strong><p>{sync.error || 'Counts stay unavailable until the directory is reconciled. Accounts that have not visited Zappa must be included.'}</p></div></div>}
    <dl className={s.metrics}><Metric label="Total users" value={report.users.total} description="Registered Clerk accounts" /><Metric label="New today" value={report.users.new_today} description="Since midnight UTC" /><Metric label="New in 7 days" value={report.users.new_7d} /><Metric label="New in 30 days" value={report.users.new_30d} /><Metric label="Active in 7 days" value={report.users.active_7d} description="Authenticated Zappa activity" /><Metric label="Total projects" value={report.projects_total} /><Metric label="Retained events" value={report.retained_events_total} description="Subject to project retention" /></dl>
    <section className={s.panel} aria-labelledby="signup-chart-title"><div className={s.sectionHead}><div><h2 id="signup-chart-title">Signup trend</h2><p>Daily registrations · last 30 days · UTC</p></div><UsersRound size={18} aria-hidden="true" /></div>
      {sync.status !== 'ready' ? <p className={s.empty}>Signup history will appear after Clerk synchronization.</p> : report.signup_series.length ? <ChartContainer config={{ count: { label: 'Signups', color: 'var(--foreground)' } }} className={s.signupChart} aria-label="Daily new Zappa registrations">
        <AreaChart accessibilityLayer data={report.signup_series} margin={{ top: 12, right: 12, bottom: 0, left: 0 }}><CartesianGrid vertical={false} stroke="var(--border)" /><XAxis dataKey="date" tickFormatter={value => new Date(value + 'T00:00:00Z').toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' })} axisLine={false} tickLine={false} minTickGap={30} /><YAxis allowDecimals={false} width={32} axisLine={false} tickLine={false} /><Area type="linear" dataKey="count" name="Signups" stroke="var(--foreground)" fill="var(--foreground)" fillOpacity={.08} strokeWidth={1.5} isAnimationActive={false} /><ChartTooltip content={<ChartTooltipContent />} /></AreaChart>
      </ChartContainer> : <p className={s.empty}>No registrations in this period.</p>}
    </section><p className={s.footnote}>App activity is measured from authenticated Zappa requests after activity tracking was introduced. It is separate from visitors on customers’ websites.</p>
  </>;
}

type Change = (changes: Record<string, string>) => void;
function SearchField({ query, change, label }: { query: URLSearchParams; change: Change; label: string }) {
  const [draft, setDraft] = useState(query.get('q') || '');
  const currentSearch = query.get('q') || '';
  useEffect(() => setDraft(currentSearch), [currentSearch]);
  const submit = (event: FormEvent) => { event.preventDefault(); change({ q: draft.trim() }); };
  const id = useId();
  return <form className={s.search} onSubmit={submit}><label htmlFor={id} className={s.srOnly}>{label}</label><Search size={15} aria-hidden="true" /><input id={id} type="search" value={draft} maxLength={200} placeholder={label} onChange={event => setDraft(event.target.value)} /><Button variant="outline" size="sm" type="submit">Search</Button></form>;
}

function SortHead({ label, field, query, change, numeric = false, defaultSort = 'signup_at' }: { label: string; field: string; query: URLSearchParams; change: Change; numeric?: boolean; defaultSort?: string }) {
  const selected = (query.get('sort') || defaultSort) === field;
  const descending = (query.get('order') || 'desc') === 'desc';
  return <TableHead className={numeric ? s.numeric : undefined} aria-sort={selected ? descending ? 'descending' : 'ascending' : undefined}><button className={s.sort} onClick={() => change({ sort: field, order: selected && descending ? 'asc' : 'desc' })}>{label}{selected && (descending ? <ArrowDown size={12} aria-hidden="true" /> : <ArrowUp size={12} aria-hidden="true" />)}</button></TableHead>;
}

function Pagination({ result, change }: { result: PageResult<unknown>; change: Change }) {
  const pages = Math.max(1, Math.ceil(result.total / result.page_size));
  return <div className={s.pagination}><p>{result.total ? `${number((result.page - 1) * result.page_size + 1)}–${number(Math.min(result.page * result.page_size, result.total))} of ${number(result.total)}` : '0 results'}</p><div><label>Rows <select aria-label="Rows per page" value={result.page_size} onChange={event => change({ page_size: event.target.value, page: '1' })}>{[25, 50, 100].map(value => <option key={value}>{value}</option>)}</select></label><Button size="icon" variant="outline" disabled={result.page <= 1} aria-label="Previous page" onClick={() => change({ page: String(result.page - 1) })}><ChevronLeft size={15} /></Button><span>Page {result.page} of {pages}</span><Button size="icon" variant="outline" disabled={result.page >= pages} aria-label="Next page" onClick={() => change({ page: String(result.page + 1) })}><ChevronRight size={15} /></Button></div></div>;
}

function UsersPage({ result, query, change }: { result: PageResult<AdminUser>; query: URLSearchParams; change: Change }) {
  const csv = new URLSearchParams(query); csv.delete('page'); csv.delete('page_size');
  return <>{result.identity_sync && result.identity_sync.status !== 'ready' && <div className={s.notice} role="status"><UsersRound size={17} aria-hidden="true" /><div><strong>User directory {result.identity_sync.status}</strong><p>{result.identity_sync.error || 'Clerk synchronization has not completed. This list may not include every registered account.'}</p></div></div>}<section className={s.panel} aria-label="Registered users"><div className={s.toolbar}><SearchField query={query} change={change} label="Search name or email" /><Button variant="outline" size="sm" asChild><a href={'/api/admin/users/export.csv' + (csv.size ? '?' + csv : '')}><Download size={14} />Export CSV</a></Button></div><div className={s.filters}>
    <label>Available sign-in method<select value={query.get('method') || 'all'} onChange={event => change({ method: event.target.value === 'all' ? '' : event.target.value })}><option value="all">All methods</option><option value="oauth_google">Google</option><option value="oauth_github">GitHub</option><option value="password">Password</option><option value="passkey">Passkey</option><option value="unknown">Unknown</option></select></label>
    <label>App activity<select value={query.get('active') || 'all'} onChange={event => change({ active: event.target.value })}><option value="all">All accounts</option><option value="7d">Active in 7 days</option><option value="30d">Active in 30 days</option><option value="never">No app activity recorded</option></select></label>
    <label>Signed up from<input type="date" value={query.get('signup_from') || ''} onChange={event => change({ signup_from: event.target.value })} /></label><label>To<input type="date" value={query.get('signup_to') || ''} onChange={event => change({ signup_to: event.target.value })} /></label>{query.size > 0 && <Button variant="ghost" size="sm" onClick={() => change({ q: '', method: '', active: '', signup_from: '', signup_to: '', sort: '', order: '', page: '1' })}>Clear filters</Button>}
  </div><Table aria-label="Registered users"><TableCaption className={s.srOnly}>Clerk account identity and aggregate project usage. All dates use UTC.</TableCaption><TableHeader><TableRow><SortHead label="User" field="name" query={query} change={change} /><SortHead label="Email" field="email" query={query} change={change} /><TableHead>Signup method</TableHead><SortHead label="Signed up" field="signup_at" query={query} change={change} /><SortHead label="Last sign-in" field="last_sign_in_at" query={query} change={change} /><SortHead label="Projects" field="project_count" query={query} change={change} numeric /><SortHead label="Retained events" field="event_count" query={query} change={change} numeric /></TableRow></TableHeader><TableBody>{result.rows.length ? result.rows.map(user => <TableRow key={user.id}><TableCell><Link className={s.userLink} href={'/admin/users/' + encodeURIComponent(user.id)}><span className={s.initials} aria-hidden="true">{(user.name || user.email || 'U').slice(0, 1).toUpperCase()}</span><span>{user.name || 'Unnamed account'}</span></Link></TableCell><TableCell>{user.email || 'No email'}</TableCell><TableCell>{methodLabel(user.signup_method)}</TableCell><TableCell className={s.nowrap}>{date(user.signup_at)}</TableCell><TableCell className={s.nowrap}>{user.last_sign_in_at ? date(user.last_sign_in_at) : 'Never signed in'}</TableCell><TableCell className={s.numeric}>{number(user.project_count)}</TableCell><TableCell className={s.numeric}>{number(user.event_count)}</TableCell></TableRow>) : <TableEmptyRow colSpan={7}>{result.identity_sync?.status && result.identity_sync.status !== 'ready' ? 'The user directory is not fully synchronized yet.' : 'No accounts match these filters.'}</TableEmptyRow>}</TableBody></Table><Pagination result={result} change={change} /><p className={s.tableNote}>Signup method is Unknown where the original method is not recorded. Linked sign-in providers are shown in user details.</p></section></>;
}

function Verified({ value }: { value: boolean }) { return <span className={s.verification} data-verified={value}>{value ? <Check size={12} aria-hidden="true" /> : <span className={s.smallDot} aria-hidden="true" />}{value ? 'Verified' : 'Unverified'}</span>; }

function ProjectTable({ rows, query, change }: { rows: AdminProject[]; query?: URLSearchParams; change?: Change }) {
  const head = (label: string, field: string, numeric = false) => query && change ? <SortHead label={label} field={field} query={query} change={change} numeric={numeric} defaultSort="event_count" /> : <TableHead className={numeric ? s.numeric : undefined}>{label}</TableHead>;
  return <Table aria-label="Projects"><TableCaption className={s.srOnly}>Project ownership, verification and retained event totals.</TableCaption><TableHeader><TableRow>{head('Project', 'domain')}<TableHead>Owner</TableHead><TableHead>Domain</TableHead>{head('Retained events', 'event_count', true)}{head('Last event', 'last_event_at')}<TableHead className={s.numeric}>Retention</TableHead></TableRow></TableHeader><TableBody>{rows.length ? rows.map(project => <TableRow key={project.id}><TableCell><strong className={s.projectName}>{project.name}</strong><span className={s.secondary}>{project.domain}</span></TableCell><TableCell><Link className={s.textLink} href={'/admin/users/' + encodeURIComponent(project.owner.id)}>{project.owner.name || project.owner.email || 'Account'}</Link></TableCell><TableCell><Verified value={project.verified} /></TableCell><TableCell className={s.numeric}>{number(project.event_count)}</TableCell><TableCell className={s.nowrap}>{project.last_event_at ? time(project.last_event_at) : 'No events received'}</TableCell><TableCell className={s.numeric}>{project.retention_days} days</TableCell></TableRow>) : <TableEmptyRow colSpan={6}>No projects match these filters.</TableEmptyRow>}</TableBody></Table>;
}

function ProjectsPage({ result, query, change }: { result: PageResult<AdminProject>; query: URLSearchParams; change: Change }) { return <section className={s.panel} aria-label="Platform projects"><div className={s.toolbar}><SearchField query={query} change={change} label="Search project or domain" /><label className={s.inlineFilter}>Domain status<select value={query.get('verified') || 'all'} onChange={event => change({ verified: event.target.value })}><option value="all">All domains</option><option value="yes">Verified</option><option value="no">Unverified</option></select></label></div><ProjectTable rows={result.rows} query={query} change={change} /><Pagination result={result} change={change} /><p className={s.tableNote}>Event totals include currently retained records. Last event is the timestamp stored with the event.</p></section>; }

function UserPage({ detail, change }: { detail: UserDetail; change: Change }) {
  const user = detail.user;
  return <><Link href="/admin/users" className={s.backDetail}><ChevronLeft size={14} />All users</Link><section className={s.panel} aria-labelledby="profile-heading"><div className={s.profileHead}><span className={s.profileAvatar} aria-hidden="true">{(user.name || user.email || 'U').slice(0, 1).toUpperCase()}</span><div><h2 id="profile-heading">{user.name || 'Unnamed account'}</h2><p>{user.email || 'No email recorded'}</p></div></div><dl className={s.profile}><div><dt>Clerk user ID</dt><dd className={s.mono}>{user.id}</dd></div><div><dt>Signup method</dt><dd>{methodLabel(user.signup_method)}</dd></div><div><dt>Available sign-in methods</dt><dd>{user.available_methods.length ? user.available_methods.map(methodLabel).join(', ') : 'Not recorded'}</dd></div><div><dt>Signed up</dt><dd>{time(user.signup_at)}</dd></div><div><dt>Last sign-in</dt><dd>{user.last_sign_in_at ? time(user.last_sign_in_at) : 'Never signed in'}</dd></div><div><dt>Last Zappa app activity</dt><dd>{time(user.last_app_activity_at)}</dd></div></dl></section><dl className={`${s.metrics} ${s.detailMetrics}`}><Metric label="Projects" value={user.project_count} /><Metric label="Retained events" value={user.event_count} description="Aggregate across this account’s projects" /></dl><section className={s.panel} aria-label="Account projects"><div className={s.sectionHead}><h2>Projects</h2><FolderOpen size={17} aria-hidden="true" /></div><ProjectTable rows={detail.projects} />{detail.projects_total !== undefined && <Pagination result={{ rows: detail.projects, total: detail.projects_total, page: detail.page || 1, page_size: detail.page_size || 25 }} change={change} />}</section><p className={s.footnote}>Customer visitor identities and individual event records are not available in administration.</p></>;
}

function SystemPage({ report }: { report: SystemHealth }) {
  return <><section className={s.panel} aria-labelledby="service-heading"><div className={s.sectionHead}><h2 id="service-heading">Current service state</h2><Activity size={17} aria-hidden="true" /></div><dl className={s.healthList}><div><dt>Database</dt><dd><span className={s.statusDot} data-ready={report.database.status === 'connected' || report.database.status === 'ok'} />{report.database.status}</dd></div><div><dt>Retention schedule</dt><dd>{report.retention.enabled ? `Every ${report.retention.interval_hours} hours` : 'Not enabled'}</dd></div><div><dt>Last observed retention run</dt><dd>{time(report.retention.last_run_at)}</dd></div><div><dt>Observation scope</dt><dd>{report.retention.scope}</dd></div></dl></section><div className={s.healthGrid}><section className={s.panel}><h2>Rate limits</h2><p className={s.healthValue}>{report.rate_limits.available ? number(report.rate_limits.observed_buckets) : 'Unavailable'}</p><p className={s.muted}>{report.rate_limits.available ? 'Observed counter buckets' : 'No stored counter history'}</p><p className={s.healthDescription}>{report.rate_limits.description}</p></section><section className={s.panel}><h2>Ingestion errors</h2><p className={s.healthValue}>Not recorded</p><p className={s.healthDescription}>{report.ingestion_errors.description}</p></section></div><section className={s.panel}><h2>What this view can tell you</h2><ul className={s.notes}>{report.notes.map(note => <li key={note}>{note}</li>)}</ul><p className={s.footnote}>No historical failure rate is inferred from request counters or instance-local state.</p></section></>;
}
