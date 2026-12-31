import { LoadingDots, Card, CardHeading, ConversationPage, Destination, EmptyState, Facts,
  IconButton, Inline, ReceiptAction, RegionFeedback, Select, Stack, Text } from '../ui'
import { readPosition, restorePosition, type ReadingPosition } from '../ui/reading'
import { clearFeedSpace, restoreShorterFeed } from '../ui/Templates'
import { EventBoundary, EventFilters, EventGroup, EventStream } from '../ui/EventStream'
import { memo, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useLocation } from '@tanstack/react-router';
import { runActiveRequest } from '../lib/wait';
import { accessRevoked, displayError, readMemoryRecord, summarySource, timelineFilters } from './timeline-data';
import type { TimelinePage } from './timeline-data';
import { TimelineItem } from './timeline-item';
import { appendOlderTimeline, timelineOptions } from './timeline-query';
import type { TimelineSelection } from './timeline-query';

const nearLatestPixels = 64;
const neverFollowLatest = -1;
const ranges = [[1, '最近 1 小时'], [6, '最近 6 小时'], [24, '最近 24 小时'],
  [72, '最近 3 天'], [168, '最近 7 天'], [720, '最近 30 天']] as const;

const defaultSelection: TimelineSelection = { hours: 24, types: '' };
const viewKey = ['timeline-view'] as const;

function positionKey({ hours, types }: TimelineSelection) {
  return [...viewKey, 'position', hours, types] as const;
}

function followsLatest(position: ReadingPosition): boolean {
  // 初始记录不足一屏时也在末尾，刷新后首次出现滚动条仍应显示最新事件。
  return position.nearLatest || (position.top === 0 && position.bottom === 0 && position.summaryOffset === undefined);
}

function isReading(list: HTMLElement): boolean {
  const selection = document.getSelection();
  return list.contains(document.activeElement) || Boolean(selection && !selection.isCollapsed &&
    (list.contains(selection.anchorNode) || list.contains(selection.focusNode)));
}

function TimelineRecords({ data }: { data: TimelinePage }) {
  const { boundary_id: boundary, message_limit: limit, working_memory: workingMemory } = data.context;
  const feedback = new Set<number>();
  const rounds = new Set<number>();
  const groups = new Map<string, ReactNode[]>();
  const rows: ReactNode[] = [];
  data.records.forEach((record, index) => {
    const context = boundary !== null && record.id >= boundary;
    const divider = context && index > 0 && boundary !== null && data.records[index - 1].id < boundary;
    const feedbackId = record.recall_feedback_reply_id ?? (record.recall_feedback_available ? record.id : null);
    const showFeedback = feedbackId !== null && !feedback.has(feedbackId);
    if (feedbackId !== null) feedback.add(feedbackId);
    if (divider) rows.push(<EventBoundary key="boundary"
      before={workingMemory ? '较早经历' : '历史（回复时不带上）'}
      after={workingMemory ? `近期焦点（最多 ${limit} 条经历）` : `当前上下文（最近 ${limit} 条对话）`} />);
    const item = <TimelineItem key={record.id} record={record} inContext={context} feedbackId={showFeedback ? feedbackId : null} />;
    if (!record.round_id) { rows.push(item); return; }
    const key = `round-${record.round_id}-${context}`;
    let group = groups.get(key);
    if (!group) {
      const title = `对话轮次 #${record.round_id}`;
      group = [];
      rows.push(<EventGroup key={key} label={title} continued={rounds.has(record.round_id)}>{group}</EventGroup>);
      rounds.add(record.round_id);
      groups.set(key, group);
    }
    group.push(item);
  });
  return rows;
}

export default function Timeline() {
  const search = useLocation({ select: location => location.searchStr });
  const source = new URLSearchParams(search).get('record');
  return source === null ? <TimelineAudit /> : <MemorySource id={Number(source)} />;
}

function MemorySource({ id }: { id: number }) {
  const valid = Number.isSafeInteger(id) && id > 0;
  const result = useQuery({ queryKey: ['timeline', 'memory-record', id],
    queryFn: ({ signal }) => readMemoryRecord(id, signal), enabled: valid, retry: false, gcTime: 0 });
  const unavailable = !valid || accessRevoked(result.error);
  return <ConversationPage fill title="时间线原件" headingId="source-title"
    actions={<>
      <Destination to="/timeline">浏览时间线</Destination>
      <Destination to="/monitor">返回观察页</Destination>
    </>}
    feed={unavailable ? <Text role="status">原件已不可用，或当前无权查看。</Text>
      : result.error ? <RegionFeedback operation="读取原件" phase="error" announcement="alert"
        message="原件读取失败。" action={{ label: '重试', pending: result.isFetching, onClick: () => void result.refetch() }} />
        : !result.data ? <LoadingDots label="正在读取原件…" />
          : <EventStream><TimelineItem record={result.data} inContext={false} feedbackId={null} /></EventStream>}
  />;
}

const RollingSummary = memo(function RollingSummary({ summary }: Pick<TimelinePage, 'summary'>) {
  const summaries = Object.entries(summary);
  if (!summaries.length) return null;
  return <Card data-layout-fixed="" aria-labelledby="console-summary-title"><Stack>
    <CardHeading level={2} id="console-summary-title" title="滚动摘要" />
    {summaries.map(([source, text]) => {
      const { title, facts } = summarySource(source);
      return <Stack key={source} gap="xs">
        <CardHeading title={title} />
        {facts && <Facts items={facts} />}
        <Text preserve="full">{text}</Text>
      </Stack>;
    })}
  </Stack></Card>;
});

function TimelineAudit() {
  const client = useQueryClient();
  const [selection, setSelection] = useState(() => client.getQueryData<TimelineSelection>(viewKey) ?? defaultSelection);
  const [allowPlaceholder, setAllowPlaceholder] = useState(false);
  const options = timelineOptions(client, selection);
  const query = useQuery({
    ...options,
    placeholderData: (previous, source) => allowPlaceholder && source?.state.status === 'success' ? previous : undefined,
  });
  const data = accessRevoked(query.error) ? undefined : query.data;
  const [olderError, setOlderError] = useState<unknown>();
  if (allowPlaceholder && (query.error || olderError)) setAllowPlaceholder(false);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const visibleData = accessRevoked(olderError) ? undefined : data;
  // 摘要属于整条时间线，筛选结果只替换事件记录。
  const [heldSummary, setHeldSummary] = useState<TimelinePage['summary']>();
  const denied = accessRevoked(query.error) || accessRevoked(olderError);
  if (denied && heldSummary) setHeldSummary(undefined);
  const summary = denied ? undefined : heldSummary ?? visibleData?.summary;
  const ready = query.isPlaceholderData ? undefined : visibleData;
  const position = useRef<ReadingPosition | undefined>(undefined);
  const displayed = useRef<TimelineSelection | undefined>(undefined);
  const inherited = useRef<ReadingPosition | undefined>(undefined);
  const anchor = useRef<ReadingPosition | undefined>(undefined);
  const olderRequest = useRef<AbortController | null>(null);

  useEffect(() => () => olderRequest.current?.abort(), []);

  useLayoutEffect(() => () => {
    // 占位期间仍是上一次结果，不能写入尚未展示的筛选项。
    if (displayed.current === selection && position.current) {
      client.setQueryData(positionKey(selection), position.current);
    }
  }, [client, selection]);

  useLayoutEffect(() => {
    const scroll = scrollRef.current;
    const list = listRef.current;
    if (!scroll) return;
    if (!ready) {
      if (!query.isPlaceholderData) clearFeedSpace(scroll);
      return;
    }
    if (displayed.current !== selection) {
      const saved = client.getQueryData<ReadingPosition>(positionKey(selection));
      const source = inherited.current ?? saved;
      if (!source) scroll.scrollTop = scroll.scrollHeight;
      else if (!restoreShorterFeed(scroll, source)) {
        if (source.summaryOffset !== undefined) restorePosition(scroll, source);
        else if (saved) restorePosition(scroll, saved);
        else restorePosition(scroll, source, 'switch');
      }
      displayed.current = selection;
    } else if (anchor.current) {
      if (!restoreShorterFeed(scroll, anchor.current)) restorePosition(scroll, anchor.current);
      anchor.current = undefined;
    } else if (position.current && followsLatest(position.current) && (!list || !isReading(list))) {
      clearFeedSpace(scroll);
      scroll.scrollTop = scroll.scrollHeight;
    } else if (position.current && !restoreShorterFeed(scroll, position.current)) {
      scroll.scrollTop = position.current.top;
    }
    position.current = readPosition(scroll, nearLatestPixels);
  }, [client, selection, ready, query.isPlaceholderData]);

  useLayoutEffect(() => {
    const scroll = scrollRef.current;
    const list = listRef.current;
    if (query.isFetching && ready && scroll && position.current &&
        (!followsLatest(position.current) || (list && isReading(list)))) {
      // 正在阅读或选取文字时，刷新应保留原文位置。
      anchor.current = readPosition(scroll, neverFollowLatest);
    }
  }, [query.isFetching, selection, ready]);

  function select(next: TimelineSelection) {
    if (next.hours === selection.hours && next.types === selection.types) return;
    const scroll = scrollRef.current;
    setHeldSummary(summary);
    if (scroll && (ready || query.isPlaceholderData)) {
      position.current = readPosition(scroll, nearLatestPixels);
      inherited.current = position.current;
    }
    olderRequest.current?.abort();
    setLoadingOlder(false);
    // 权限错误或失败后不允许旧查询重新充当占位内容。
    setAllowPlaceholder(Boolean(visibleData && !query.error && !olderError));
    setOlderError(undefined);
    anchor.current = undefined;
    client.setQueryData(viewKey, next);
    void runActiveRequest(() => client.fetchQuery(timelineOptions(client, next))).catch(() => undefined);
    setSelection(next);
  }

  async function loadOlder() {
    if (!ready?.next_before_id || olderRequest.current) return;
    const controller = new AbortController();
    olderRequest.current = controller;
    setLoadingOlder(true);
    setOlderError(undefined);
    try {
      await runActiveRequest(() => appendOlderTimeline(client, selection, controller.signal, () => {
        const scroll = scrollRef.current;
        if (scroll) anchor.current = readPosition(scroll, neverFollowLatest);
      }));
    } catch (error) {
      if (!controller.signal.aborted) setOlderError(error);
    } finally {
      if (olderRequest.current === controller) {
        olderRequest.current = null;
        setLoadingOlder(false);
      }
    }
  }

  function refresh() {
    setOlderError(undefined);
    void runActiveRequest(() => query.refetch()).then(result => {
      if (result.isSuccess) setHeldSummary(result.data.summary);
    });
  }

  const error = olderError ?? query.error;
  const busy = query.isFetching || query.isPlaceholderData || loadingOlder;
  return <ConversationPage fill title="时间线" headingId="console-timeline-title"
    actions={<IconButton icon="refresh" label="刷新时间线" onClick={busy ? undefined : refresh} aria-disabled={busy} />}
    feedRef={scrollRef} feedLabel="时间线记录" busy={busy}
    onScroll={event => {
      if (!ready) return;
      position.current = readPosition(event.currentTarget, nearLatestPixels, query.isFetching);
      if (query.isFetching) {
        const reading = listRef.current && isReading(listRef.current);
        anchor.current = reading ? readPosition(event.currentTarget, neverFollowLatest) : position.current;
      }
    }}
    feed={<Stack>
      {query.isPending && <LoadingDots label="正在读取时间线…" />}
      {visibleData && <Stack inert={query.isPlaceholderData}>
        {(visibleData.has_more || visibleData.next_before_id !== null) && <Inline justify="center">
          {visibleData.has_more && <IconButton icon="refresh" label="还有新记录，继续同步" size="sm" disabled={busy} onClick={refresh} />}
          {visibleData.next_before_id !== null && <ReceiptAction icon="history" operation="加载更早的记录" label="加载更早的"
            phase={loadingOlder ? 'pending' : 'idle'} loadingLabel="正在读取…" disabled={query.isFetching}
            onClick={() => void loadOlder()} />}
        </Inline>}
        {visibleData.records.length
          ? <EventStream ref={listRef} busy={busy}><TimelineRecords data={visibleData} /></EventStream>
          : <EmptyState title="这个时间范围里没有记录。" />}
      </Stack>}
      {summary && <RollingSummary summary={summary} />}
    </Stack>}
    activity={<RegionFeedback operation="同步时间线" phase={error ? 'error' : 'idle'} announcement="alert"
      message={error ? displayError(error) : undefined}
      action={error ? { label: '重试', disabled: busy, onClick: olderError && data ? () => void loadOlder() : refresh } : undefined} />}
    footer={<EventFilters label="事件筛选" choices={timelineFilters} value={selection.types}
      onChange={types => select({ ...selection, types })}
      range={<Select value={selection.hours} aria-label="时间范围"
        options={ranges.map(([hours, label]) => ({ value: String(hours), label }))}
        onChange={event => select({ ...selection, hours: Number(event.target.value) })} />} />}
  />;
}
