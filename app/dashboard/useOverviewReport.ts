'use client';

import { useCallback, useEffect, useRef } from 'react';
import useSWR from 'swr';
import type { AttributionModel, Range, Report } from './reporting';

type Options = {
  projectId: string;
  range: Range | null;
  model: AttributionModel;
  conversionEvent: string;
  refresh: number;
  /** Skip the request entirely (used for on-demand comparisons). */
  enabled?: boolean;
};

async function fetchReport(url: string): Promise<{ url: string; report: Report }> {
  const response = await fetch(url, { credentials: 'same-origin', cache: 'no-store', signal: AbortSignal.timeout(15_000) });
  if (!response.ok) throw new Error(`Overview unavailable (${response.status}).`);
  return { url, report: await response.json() as Report };
}

/** Fetches the shared UTC overview report used by Overview, Acquisition, Campaigns and Pages. */
export default function useOverviewReport({ projectId, range, model, conversionEvent, refresh, enabled = true }: Options) {
  const params = new URLSearchParams({ start: range?.start ?? '', end: range?.end ?? '', model });
  if (conversionEvent) params.set('conversion_event', conversionEvent);
  const active = enabled && Boolean(projectId && range?.start && range.end);
  const key = active ? `/api/projects/${encodeURIComponent(projectId)}/overview?${params}` : null;
  const { data, error, isLoading, isValidating, mutate } = useSWR(key, fetchReport, {
    dedupingInterval: 30_000,
    keepPreviousData: true,
    revalidateOnFocus: true,
    focusThrottleInterval: 30_000,
  });
  const report = active && data?.url.startsWith(`/api/projects/${encodeURIComponent(projectId)}/overview?`)
    ? data.report
    : null;
  const previousRefresh = useRef(refresh);
  useEffect(() => {
    if (previousRefresh.current === refresh) return;
    previousRefresh.current = refresh;
    if (key) void mutate();
  }, [refresh, key, mutate]);
  const retry = useCallback(() => { void mutate(); }, [mutate]);
  return {
    report,
    loading: active && (isLoading || isValidating),
    showingPrevious: Boolean(report && data?.url !== key),
    error: error instanceof Error ? error.message : '',
    retry,
  };
}
