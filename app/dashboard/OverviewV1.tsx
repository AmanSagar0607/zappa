'use client';
import { ReportMoreLink } from '@/components/ui/report-more-link';
import SectionHeading from './SectionHeading';
import { DashboardSkeleton } from './loading-ui';
import { Empty, EmptyHeader, EmptyDescription } from '@/components/ui/empty';

import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { Info, Users, Activity, Files, Target, Compass, Megaphone, CircleDollarSign } from 'lucide-react';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import type { AnalyticsSection } from './navigation';
import { display, displayPagePath, eventLabel, formatIstStamp, type AttributionModel, type Metrics, type Report } from './reporting';
import s from './overview-v1.module.css';
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs';
import RankedList from './ai-traffic/RankedList';
import { DEFAULT_VIEW, shapeTraffic, sourcePages, getExplorer } from './ai-traffic/data';
import OverviewRange from './ai-traffic/OverviewRange';
import { DAY, HOUR, clampWindow, fitWindow, zoomWindow, type WindowRange } from './ai-traffic/chart-model';
import { Button } from '@/components/ui/button';
import { ButtonGroup } from '@/components/ui/button-group';
import aiStyles from './ai-traffic/ai-traffic.module.css';
import TrafficChart from './TrafficChart';
import SourceDetails, { MissingAttribution } from './SourceDetails';
import { attributionValue, sourceLabel } from './attribution';
import CampaignLinkBuilder from './CampaignLinkBuilder';
import MetricTrend from './MetricTrend';
import OverviewStats from './OverviewStats';
import { TableEmpty, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';

type Props = {
  projectId?: string;
  pageviews?: { date: string; pageviews: number }[];
  report: Report | null;
  loading: boolean;
  error: string;
  onRetry: () => void;
  model: AttributionModel;
  conversionEvent: string;
  filtered: boolean;
  audience?: ReactNode;
  devices?: ReactNode;
  previewMotion?: boolean;
  onNavigate: (section: AnalyticsSection) => void;
};

const PRIMARY_METRICS: { key: keyof Metrics; label: string; description: string; rate?: boolean }[] = [
  { key: 'visitors', label: 'Unique visitors', description: 'Distinct visitor IDs with events in this period.' },
  { key: 'sessions', label: 'Sessions', description: 'Server-assigned sessions starting in this period.' },
  { key: 'pageviews', label: 'Page views', description: 'Pageview events in this period.' },
  { key: 'conversion_rate', label: 'Conversion rate', description: 'Converted visitors divided by unique visitors.', rate: true },
];

const SECONDARY_METRICS: { key: keyof Metrics; label: string; description: string }[] = [
  { key: 'new_visitors', label: 'New visitors', description: 'First observed in retained project history during this period.' },
  { key: 'returning_visitors', label: 'Returning visitors', description: 'Observed before this period in retained project history.' },
  { key: 'conversions', label: 'Converted visitors', description: 'Distinct visitors who triggered the selected conversion event.' },
];

function formatMetric(value: number | null, rate = false) {
  if (value == null) return '—';
  return rate ? `${(value * 100).toFixed(1)}%` : Math.round(value).toLocaleString();
}

function AnimatedMetric({ value, rate = false, active, delay = 0 }: {
  value: number | null;
  rate?: boolean;
  active: boolean;
  delay?: number;
}) {
  const counterRef = useRef<HTMLSpanElement>(null);
  const [visible, setVisible] = useState(false);
  const [progress, setProgress] = useState(0);
  const [started, setStarted] = useState(false);
  const completeRef = useRef(false);

  useEffect(() => {
    if (!active || !counterRef.current) return;
    const element = counterRef.current;
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches || !('IntersectionObserver' in window)) {
      setVisible(true);
      return;
    }
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) {
        setVisible(true);
        observer.disconnect();
      }
    }, { threshold: 0.2 });
    observer.observe(element);
    return () => observer.disconnect();
  }, [active]);

  useEffect(() => {
    if (!active || !visible || completeRef.current) return;
    const motionPreference = window.matchMedia('(prefers-reduced-motion: reduce)');
    let frame = 0;
    let timeout = 0;
    const finish = () => {
      window.clearTimeout(timeout);
      cancelAnimationFrame(frame);
      completeRef.current = true;
      setStarted(true);
      setProgress(value ?? 0);
    };

    if (motionPreference.matches || value == null) {
      finish();
      return;
    }

    const onMotionPreferenceChange = () => {
      if (motionPreference.matches) finish();
    };
    motionPreference.addEventListener('change', onMotionPreferenceChange);
    timeout = window.setTimeout(() => {
      const startedAt = performance.now();
      const duration = 1050;
      setStarted(true);
      const tick = (now: number) => {
        if (motionPreference.matches) {
          finish();
          return;
        }
        const linear = Math.min(1, (now - startedAt) / duration);
        const eased = 1 - Math.pow(1 - linear, 4);
        setProgress(value * eased);
        if (linear < 1) frame = requestAnimationFrame(tick);
        else {
          finish();
        }
      };
      frame = requestAnimationFrame(tick);
    }, delay);

    return () => {
      window.clearTimeout(timeout);
      cancelAnimationFrame(frame);
      motionPreference.removeEventListener('change', onMotionPreferenceChange);
    };
  }, [active, delay, value, visible]);

  const current = active && !started ? 0 : started ? progress : (value ?? 0);
  return <span ref={counterRef} aria-label={formatMetric(value, rate)}>{formatMetric(value == null ? null : current, rate)}</span>;
}

export default function OverviewV1({ projectId, pageviews, report, loading, error, onRetry, model, conversionEvent, audience, devices, previewMotion = false, onNavigate }: Props) {
  const [sourceSearch, setSourceSearch] = useState('');
  const [trafficDescriptionOpen, setTrafficDescriptionOpen] = useState(false);
  const [overviewTab, setOverviewTab] = useState<'acquisition' | 'pages' | 'activity'>('acquisition');
  const [chartVisible, setChartVisible] = useState(false);
  const [reducedMotion, setReducedMotion] = useState(false);
  const overviewRef = useRef<HTMLElement>(null);
  const [trafficView, setTrafficView] = useState<"combined" | "human" | "ai">("combined");
  const [pinnedAgent, setPinnedAgent] = useState<string | null>(null);
  const [selection, setSelection] = useState<{ scope: string; range: WindowRange; mode: "fit" | "full" | "custom" }>();
  const [previewRange, setPreviewRange] = useState<WindowRange | null>(null);
  const chartRef = useRef<HTMLElement>(null);
  const explorer = getExplorer(report?.ai_traffic);
  const full = { from: Date.parse(report?.start ?? ''), to: Date.parse(report?.end ?? '') + DAY };
  const scope = [projectId, report?.start, report?.end].join(':');
  const minimum = Math.min(full.to - full.from, report?.start === report?.end ? HOUR : DAY);
  const fittedRange = fitWindow([
    ...(report?.series.map(point => ({ date: point.date, total: point.visitors + point.sessions })) ?? []),
    ...(explorer?.current.crawler_buckets.map(point => ({ date: point.date, total: point.requests })) ?? []),
  ].sort((a, b) => Date.parse(a.date) - Date.parse(b.date)), full);
  const range = selection?.scope === scope ? clampWindow(selection.range, full, minimum) : fittedRange;
  const displayedRange = previewRange ?? range;
  const commitRange = (next: WindowRange, mode: "fit" | "full" | "custom" = "custom") => {
    setSelection({ scope, range: next, mode });
    setPreviewRange(null);
  };
  const fit = () => commitRange(fittedRange, "fit");
  const rangeMode = selection?.scope === scope ? selection.mode : "fit";
  const visibleSeries = report?.series.filter(point => {
    const start = Date.parse(point.date);
    return start < displayedRange.to && start + (point.date.includes('T') ? HOUR : DAY) > displayedRange.from;
  }) ?? [];
  const visibleAgents = useMemo(() => {
    if (!explorer || !report) return null;
    const current = { ...explorer.current, crawler_buckets: explorer.current.crawler_buckets.filter(bucket => {
      const timestamp = Date.parse(bucket.date);
      return timestamp >= displayedRange.from && timestamp < displayedRange.to;
    }) };
    return shapeTraffic({ ...explorer, current }, DEFAULT_VIEW, report.start, report.end);
  }, [explorer, report, displayedRange.from, displayedRange.to]);
  const agentPages = explorer && pinnedAgent ? sourcePages(explorer, DEFAULT_VIEW, pinnedAgent, displayedRange) : [];
  const acquisition = useMemo(() => {
    const needle = sourceSearch.trim().toLocaleLowerCase();
    const rows = report?.acquisition ?? [];
    return needle
      ? rows.filter((row) => [sourceLabel(row.source), row.source, row.medium, row.campaign].some((value) => value?.toLocaleLowerCase().includes(needle)))
      : rows;
  }, [report, sourceSearch]);
  const sparse = useMemo(
    () => (report?.series.filter((point) => point.visitors || point.sessions).length ?? 0) <= 2,
    [report],
  );
  const insightTabs = ([['acquisition', 'Acquisition'], ['pages', 'Landing pages'], ['activity', 'Recent activity']] as const)
    .filter(([key]) => key === 'acquisition' ? report?.acquisition.length : key === 'pages' ? report?.landing_pages.length : report?.recent_activity.length);
  const activeOverviewTab = insightTabs.some(([key]) => key === overviewTab) ? overviewTab : insightTabs[0]?.[0];

  useEffect(() => {
    const preference = window.matchMedia('(prefers-reduced-motion: reduce)');
    const updatePreference = () => setReducedMotion(preference.matches);
    updatePreference();
    preference.addEventListener('change', updatePreference);
    return () => preference.removeEventListener('change', updatePreference);
  }, []);

  useEffect(() => {
    if (!previewMotion || !overviewRef.current) return;
    const root = overviewRef.current;
    const chart = chartRef.current;
    const targets = Array.from(root.querySelectorAll<HTMLElement>('[data-preview-reveal]'));
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches || !('IntersectionObserver' in window)) {
      targets.forEach((target) => target.dataset.previewVisible = 'true');
      setChartVisible(true);
      return;
    }

    const observer = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting && entry.target instanceof HTMLElement) {
          entry.target.dataset.previewVisible = 'true';
          if (entry.target === chart) setChartVisible(true);
          observer.unobserve(entry.target);
        }
      });
    }, { threshold: 0.12, rootMargin: '0px 0px -6% 0px' });
    targets.forEach((target) => observer.observe(target));
    return () => observer.disconnect();
  }, [previewMotion]);

  return (
    <section ref={overviewRef} className={`${s.overview}${previewMotion ? ` ${s.previewMotion}` : ''}`} id="overview" tabIndex={-1} aria-label="Business overview" aria-busy={loading}>
      {loading && !report ? (
        <DashboardSkeleton conversion={Boolean(conversionEvent)} />
      ) : error && !report ? (
        <div className={s.error} role="alert">
          <strong>Could not load overview</strong>
          <p>{error}</p>
          <button type="button" onClick={onRetry}>
            Try again
          </button>
        </div>
      ) : (
        report && (
          <>
            <div className={s.statsDevicesGrid}>
              <OverviewStats report={report} pageviews={pageviews} />
              {devices && <div className={s.audience}>{devices}</div>}
            </div>
            {conversionEvent && <div className={s.kpis} aria-label="Conversion rate" data-preview-reveal data-preview-visible={previewMotion ? 'false' : undefined}>
              {PRIMARY_METRICS.filter((metric) => metric.key === 'conversion_rate').map((metric, index) => (
                <div className={s.kpi} key={metric.key} data-metric={metric.key}>
                  <span>
                    <span className={s.metricIcon} aria-hidden="true">{metric.key === 'visitors' ? <Users size={15} /> : metric.key === 'sessions' ? <Activity size={15} /> : metric.key === 'pageviews' ? <Files size={15} /> : <Target size={15} />}</span>{metric.label}{' '}
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <button type="button" className={s.info} aria-label={`About ${metric.label.toLowerCase()}`}>
                          <Info size={13} aria-hidden="true" />
                        </button>
                      </TooltipTrigger>
                      <TooltipContent sideOffset={6}>{metric.description}</TooltipContent>
                    </Tooltip>
                  </span>
                  {metric.key === 'conversion_rate' && !conversionEvent ? (
                    <div className={s.unconfigured}>
                      <strong>Not configured</strong>
                      <button type="button" onClick={() => onNavigate('goals')}>Add a goal</button>
                    </div>
                  ) : (
                    <>
                      <strong>{previewMotion
                        ? <AnimatedMetric value={report.metrics[metric.key]} rate={metric.rate} active={previewMotion} delay={560 + index * 100} />
                        : display(report.metrics[metric.key], metric.rate)}</strong>
                      <MetricTrend
                        label={metric.label}
                        current={report.metrics[metric.key]}
                        previous={report.previous[metric.key]}
                        values={metric.key === 'visitors' || metric.key === 'sessions'
                          ? report.series.map((point) => ({ date: point.date, value: point[metric.key as 'visitors' | 'sessions'] }))
                          : undefined}
                      />
                      {metric.key === 'pageviews' && <small className={s.metricContext}>Total page loads in this period</small>}
                      {metric.key === 'visitors' && <small className={s.audienceNote}><span>{display(report.metrics.new_visitors)} new</span><span aria-hidden="true">&middot;</span><span>{display(report.metrics.returning_visitors)} returning</span></small>}

                    </>
                  )}
                </div>
              ))}
            </div>}

            {conversionEvent && <div className={s.secondaryStats} aria-label="Audience metrics" data-preview-reveal data-preview-visible={previewMotion ? 'false' : undefined}>
              {SECONDARY_METRICS.filter((metric) => metric.key === 'conversions').map((metric, index) => (
                <div className={s.secondaryStat} key={metric.key}>
                  <span>{metric.label}{' '}
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <button type="button" className={s.info} aria-label={`About ${metric.label.toLowerCase()}`}>
                          <Info size={13} aria-hidden="true" />
                        </button>
                      </TooltipTrigger>
                      <TooltipContent sideOffset={6}>{metric.description}</TooltipContent>
                    </Tooltip>
                  </span>
                  {metric.key === 'conversions' && !conversionEvent ? (
                    <div className={s.unconfigured}>
                      <strong>Not configured</strong>
                      <button type="button" onClick={() => onNavigate('goals')}>Add a goal</button>
                    </div>
                  ) : (
                    <strong>{previewMotion
                      ? <AnimatedMetric value={report.metrics[metric.key]} active={previewMotion} delay={970 + index * 100} />
                      : display(report.metrics[metric.key])}</strong>
                  )}
                </div>
              ))}
            </div>}


            <section ref={chartRef} className={`${s.chart} ${s.trafficCard}`} data-preview-reveal data-preview-visible={previewMotion ? 'false' : undefined}>
              <header className={s.trafficHeader}>
                <SectionHeading icon={<Activity aria-hidden="true" />}>Traffic overview</SectionHeading>
              </header>
              <Tabs value={trafficView} onValueChange={value => setTrafficView(value as typeof trafficView)}>
                <TabsList aria-label="Traffic view">
                  <TabsTrigger value="combined" id="traffic-combined" aria-controls="traffic-plot">Combined</TabsTrigger>
                  <TabsTrigger value="human" id="traffic-human" aria-controls="traffic-plot">Visitors &amp; sessions</TabsTrigger>
                  <TabsTrigger value="ai" id="traffic-ai" aria-controls="traffic-plot">AI traffic</TabsTrigger>
                </TabsList>
                <div className={s.aiTrafficGrid} data-split={trafficView === 'ai' && Boolean(visibleAgents?.rankings.length) || undefined}>
                  <div className={s.aiTrafficGraph}>
                <div id="traffic-plot" role="tabpanel" tabIndex={0} aria-labelledby={`traffic-${trafficView}`}>
                  <TrafficChart data={visibleSeries} sparse={sparse} showHuman={trafficView !== 'ai'}
                    ai={trafficView === 'human' ? undefined : explorer?.current ?? null}
                    animate={previewMotion} animationActive={chartVisible} reducedMotion={reducedMotion} />
                </div>
                <div className={`${aiStyles.root} ${s.timelineWrapper}`}>
                  <OverviewRange full={full} range={range} minimum={minimum} step={minimum} timezone="UTC"
                    onPreview={setPreviewRange} onCommit={commitRange}
                    controls={<ButtonGroup className={aiStyles.timelineControls} aria-label="Timeline range and zoom">
                      <Button variant="outline" size="sm" aria-pressed={rangeMode === "full"} onClick={() => commitRange(full, "full")}>Full range</Button>
                      <Button variant="outline" size="icon-sm" aria-label="Zoom out" onClick={() => commitRange(zoomWindow(range, full, 2, undefined, minimum))}>−</Button>
                      <Button variant="outline" size="icon-sm" aria-label="Zoom in" onClick={() => commitRange(zoomWindow(range, full, .5, undefined, minimum))}>+</Button>
                      <Button variant="outline" size="sm" aria-pressed={rangeMode === "fit"} onClick={fit}>Fit</Button>
                    </ButtonGroup>} />

                </div>
                  </div>
                  <div className={`${aiStyles.root} ${s.aiAgentColumn}`} hidden={trafficView !== 'ai' || !visibleAgents?.rankings.length}>
                  {trafficView === 'ai' && visibleAgents && visibleAgents.rankings.length > 0 && <RankedList
                    pages={agentPages} referralMetric="Visitors" rows={visibleAgents.rankings} total={visibleAgents.total}
                    grouping="sources" highlighted={null} pinned={pinnedAgent} onHighlight={() => {}}
                    onPin={setPinnedAgent} compare={false} crawlerView />}
                  </div>
                </div>
              </Tabs>
            </section>
            {audience && <div className={s.audience}>{audience}</div>}
            {insightTabs.length > 0 && <div className={s.trafficDetailsFull}>

              {(report.acquisition.length > 0 || report.landing_pages.length > 0 || report.recent_activity.length > 0) && <section className={`${s.panel} ${s.quickInsights}`} aria-labelledby="quick-insights-title">
                <div className={s.sectionHead}>
                  <div><span className={s.eyebrow}>EXPLORE</span><SectionHeading id="quick-insights-title" icon={<Compass aria-hidden="true" />}>Traffic details</SectionHeading></div>
                </div>
                <div className={s.insightTabs} data-reui-tabs role="tablist" aria-label="Traffic details" onKeyDown={(event) => {
                  const tabs = insightTabs.map(([key]) => key);
                  const current = tabs.indexOf(activeOverviewTab!);
                  const next = event.key === 'ArrowRight' ? (current + 1) % tabs.length : event.key === 'ArrowLeft' ? (current + tabs.length - 1) % tabs.length : -1;
                  if (next >= 0) {
                    event.preventDefault();
                    setOverviewTab(tabs[next]);
                    event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]')[next]?.focus();
                  }
                }}>
                  {insightTabs.map(([key, label]) => (
                    <button key={key} type="button" role="tab" id={`insight-tab-${key}`} aria-controls="insight-tab-panel" aria-selected={activeOverviewTab === key} tabIndex={activeOverviewTab === key ? 0 : -1} onClick={() => setOverviewTab(key)}>{label}</button>
                  ))}
                </div>
                <div className={s.insightRows} role="tabpanel" id="insight-tab-panel" aria-labelledby={`insight-tab-${activeOverviewTab}`}>
                  {activeOverviewTab === 'acquisition' && <>
                <div className={`${s.sourceTools} ${s.sourceCampaignTools}`}>
                  <label>
                    Search sources
                    <input
                      type="search"
                      value={sourceSearch}
                      onChange={(event) => setSourceSearch(event.target.value)}
                      placeholder="Source, medium or campaign"
                    />
                  </label>
                  <CampaignLinkBuilder className={s.sourceCampaignAction} />
                </div>
                <p className={s.sourceNote}>
                  Showing {acquisition.length} source {acquisition.length === 1 ? 'group' : 'groups'}. Open acquisition for filters, sorting, and export.
                </p>
                {acquisition.length ? (
                  <div className={s.scroll}>
                    <Table>
                      <TableHeader>
                        <TableRow>
                          <TableHead scope="col">Source</TableHead>
                          <TableHead scope="col">Campaign</TableHead>
                          <TableHead scope="col">Visitors</TableHead>
                          <TableHead scope="col">Sessions</TableHead>
                        </TableRow>
                      </TableHeader>
                      <TableBody>
                        {acquisition.slice(0, 8).map((row, index) => (
                          <TableRow key={`${row.source}-${row.medium}-${row.campaign}-${index}`}>
                            <TableCell><SourceDetails row={row} model={model} /></TableCell>
                            <TableCell>{attributionValue(row.campaign) || <MissingAttribution label="No campaign recorded" />}</TableCell>
                            <TableCell>{display(row.visitors)}</TableCell>
                            <TableCell>{display(row.sessions)}</TableCell>
                          </TableRow>
                        ))}
                      </TableBody>
                    </Table>
                  </div>
                ) : (
                  <TableEmpty>
                    {sourceSearch ? 'No acquisition sources match this search.' : 'No acquisition sources in this period.'}
                  </TableEmpty>
                )}
                              <div className={s.sectionFooter}>
                  <ReportMoreLink
                    href="#acquisition"
                    onClick={(event) => {
                      event.preventDefault();
                      onNavigate('acquisition');
                    }}
                  >
                    Open acquisition
                  </ReportMoreLink>
                </div>
                  </>}
                  {activeOverviewTab === 'pages' && <>
                {report.landing_pages.length ? (
                  <div className={s.scroll}>
                    <Table>
                      <TableHeader>
                        <TableRow>
                          <TableHead scope="col">Page</TableHead>
                          <TableHead scope="col">Visitors</TableHead>
                          <TableHead scope="col">Sessions</TableHead>
                          <TableHead scope="col">Conversions</TableHead>
                          <TableHead scope="col">Rate</TableHead>
                        </TableRow>
                      </TableHeader>
                      <TableBody>
                        {report.landing_pages.slice(0, 8).map((row) => (
                          <TableRow key={row.path}>
                            <TableCell>{row.path}</TableCell>
                            <TableCell>{display(row.visitors)}</TableCell>
                            <TableCell>{display(row.sessions)}</TableCell>
                            <TableCell>{display(row.conversions)}</TableCell>
                            <TableCell>{display(row.conversion_rate, true)}</TableCell>
                          </TableRow>
                        ))}
                      </TableBody>
                    </Table>
                  </div>
                ) : (
                  <TableEmpty>Landing pages appear after page views arrive.</TableEmpty>
                )}
                              <div className={s.sectionFooter}>
                  <ReportMoreLink
                    href="#pages"
                    onClick={(event) => {
                      event.preventDefault();
                      onNavigate('pages');
                    }}
                  >
                    Page analytics
                  </ReportMoreLink>
                </div>
                  </>}
                  {activeOverviewTab === 'activity' && <>
                {report.recent_activity.length ? (
                  <ul className={s.activity}>
                    {report.recent_activity.slice(0, 6).map((event, index) => (
                      <li key={`${event.occurred_at}-${index}`}>
                        <div>
                          <strong>{eventLabel(event.name)}</strong>
                          <span>{displayPagePath(event.path)}</span>
                        </div>
                        <time dateTime={event.occurred_at}>
                          {formatIstStamp(event.occurred_at)}
                        </time>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <Empty className={s.empty}><EmptyHeader><EmptyDescription>No events in this period.</EmptyDescription></EmptyHeader></Empty>
                )}
                <div className={s.sectionFooter}>
                  <ReportMoreLink href="#events" onClick={(event) => { event.preventDefault(); onNavigate('events'); }}>Open events</ReportMoreLink>
                </div>
                  </>}
                </div>
              </section>}


            </div>}

            {report.campaigns.length > 0 && <div className={s.twoCol}>
              {report.campaigns.length > 0 && <section className={s.panel} id="campaigns" data-preview-reveal data-preview-visible={previewMotion ? 'false' : undefined}>
                <div className={s.sectionHead}>
                  <div>
                    <span className={s.eyebrow}>CAMPAIGNS</span>
                    <SectionHeading icon={<Megaphone aria-hidden="true" />}>Campaign performance</SectionHeading>
                    <p>Observed campaign traffic</p>
                  </div>
                  <a
                    href="#campaigns"
                    onClick={(event) => {
                      event.preventDefault();
                      onNavigate('campaigns');
                    }}
                  >
                    Open campaigns →
                  </a>
                </div>
                {report.campaigns.length ? (
                  <div className={s.scroll}>
                    <Table>
                      <TableHeader>
                        <TableRow>
                          <TableHead scope="col">Campaign</TableHead>
                          <TableHead scope="col">Source</TableHead>
                          <TableHead scope="col">Visitors</TableHead>
                        </TableRow>
                      </TableHeader>
                      <TableBody>
                        {report.campaigns.slice(0, 8).map((row, index) => (
                          <TableRow key={`${row.campaign}-${row.source}-${index}`}>
                            <TableCell>{row.campaign}</TableCell>
                            <TableCell>{attributionValue(row.source) || <MissingAttribution label="No source recorded" />}</TableCell>
                            <TableCell>{display(row.visitors)}</TableCell>
                          </TableRow>
                        ))}
                      </TableBody>
                    </Table>
                  </div>
                ) : null}
              </section>}
            </div>}

            <section className={s.inactiveSection} aria-label="Additional reporting" data-preview-reveal data-preview-visible={previewMotion ? 'false' : undefined}>
              <div className={s.inactiveHeading}>
                <span className={s.eyebrow}>NOT ACTIVE YET · {Number(!conversionEvent) + Number(report.campaigns.length === 0) + 1}</span>
                <span>Configure report metrics and review data requirements.</span>
              </div>
              <div className={s.inactiveCards}>
                {!conversionEvent && <article className={s.inactiveCard}>
                  <SectionHeading icon={<Target aria-hidden="true" />}>Conversion tracking</SectionHeading>
                  <p>No conversion event is selected for this report. Review your goals and choose the event you want to measure.</p>
                  <a href="#goals" onClick={(event) => { event.preventDefault(); onNavigate('goals'); }}>Add a goal →</a>
                </article>}
                {report.campaigns.length === 0 && <article className={s.inactiveCard}>
                  <SectionHeading icon={<Megaphone aria-hidden="true" />}>Campaigns</SectionHeading>
                  <p>No campaign activity is recorded in this report. Use UTM parameters on incoming links to identify campaign traffic.</p>
                  <a href="#campaigns" onClick={(event) => { event.preventDefault(); onNavigate('campaigns'); }}>Campaign setup →</a>
                </article>}
                <article className={s.inactiveCard} id="revenue">
                  <SectionHeading icon={<CircleDollarSign aria-hidden="true" />}>Revenue</SectionHeading>
                  <p>Revenue requires verified payment data from a connected integration. Review the revenue section for setup and availability.</p>
                  <a href="#revenue" onClick={(event) => { event.preventDefault(); onNavigate('revenue'); }}>What’s required →</a>
                </article>
              </div>
            </section>
          </>
        )
      )}
    </section>
  );
}
