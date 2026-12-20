import { queryOptions } from '@tanstack/react-query';
import type { QueryClient } from '@tanstack/react-query';
import { incrementalUpdates } from '../lib/auth';
import { queryKeys } from '../lib/query';
import { accessRevoked, mergeTimelinePages, readTimeline, refreshTimeline } from './timeline-data';
import type { TimelinePage } from './timeline-data';

export interface TimelineSelection { hours: number; types: string }
const pageLimit = 100;

export function timelineOptions(client: QueryClient, { hours, types }: TimelineSelection) {
  const queryKey = [...queryKeys.timeline, 'records', hours, types] as const;
  const currentPage = () => client.getQueryData<TimelinePage>(queryKey);
  return queryOptions({
    queryKey,
    queryFn: async ({ signal }) => {
      const cached = currentPage();
      const canMerge = cached && !accessRevoked(client.getQueryState(queryKey)?.error);
      if (!canMerge || !incrementalUpdates()) return readTimeline(hours, pageLimit, signal, types);
      let page = await refreshTimeline(cached, hours, pageLimit, signal, types, currentPage);
      if (!page.has_more || page.since_id <= cached.since_id) return page;
      // Bound each recovery to the latest snapshot, even if writers keep appending.
      const target = (await readTimeline(hours, 1, signal, types)).since_id;
      while (page.has_more && page.since_id < target) {
        signal.throwIfAborted();
        const next = await refreshTimeline(page, hours, pageLimit, signal, types);
        if (next.since_id <= page.since_id) break;
        page = next;
      }
      return page;
    },
  });
}

export async function appendOlderTimeline(
  client: QueryClient, selection: TimelineSelection, signal: AbortSignal, beforeMerge: () => void,
): Promise<void> {
  const key = timelineOptions(client, selection).queryKey;
  const query = client.getQueryCache().find<TimelinePage>({ queryKey: key, exact: true });
  const beforeId = query?.state.data?.next_before_id;
  if (!query || !beforeId || accessRevoked(query.state.error)) return;
  try {
    const older = await readTimeline(selection.hours, pageLimit, signal, selection.types, { before_id: beforeId });
    const current = client.getQueryCache().find({ queryKey: key, exact: true });
    if (signal.aborted || current !== query || !query.state.data || accessRevoked(query.state.error)) return;
    beforeMerge();
    client.setQueryData<TimelinePage>(key, page => page && mergeTimelinePages(older, page));
  } catch (error) {
    if (signal.aborted) return;
    if (accessRevoked(error)) {
      await client.cancelQueries({ queryKey: key, exact: true });
      if (client.getQueryCache().find({ queryKey: key, exact: true }) === query) {
        query.setState({ data: undefined, dataUpdatedAt: 0, error: error as Error, status: 'error' });
      }
    }
    throw error;
  }
}
