import { LoadingDots, Card, CardHeading, ConversationPage, Destination, EmptyState, Facts,
  IconButton, Inline, ReceiptAction, RegionFeedback, Select, Stack, Text } from '../ui'
import { captureMessageAnchor, restoreMessageAnchor, type MessageAnchor } from '../ui/message-anchor'
import { EventBoundary, EventFilters, EventGroup, EventStream } from '../ui/EventStream'
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useLocation } from '@tanstack/react-router';
import { runActiveRequest } from '../lib/wait';
import { accessRevoked, displayError, readMemoryRecord, summarySource, timelineFilters } from './timeline-data';
import type { TimelinePage } from './timeline-data';
import { TimelineItem } from './timeline-item';
import { appendOlderTimeline, timelineOptions } from './timeline-query';
import type { TimelineSelection } from './timeline-query';

const nearLatestPixels = 64;
const ranges = [[1, '最近 1 小时'], [6, '最近 6 小时'], [24, '最近 24 小时'],
  [72, '最近 3 天'], [168, '最近 7 天'], [720, '最近 30 天']] as const;

interface ReadingPosition { top: number; ratio: number; nearLatest: boolean }

const defaultSelection: TimelineSelection = { hours: 24, types: '' };
const viewKey = ['timeline-view'] as const;

function readPosition(scroll: HTMLElement): ReadingPosition {
  const range = scroll.scrollHeight - scroll.clientHeight;
  return { top: scroll.scrollTop, ratio: range > 0 ? scroll.scrollTop / range : 0, nearLatest: range - scroll.scrollTop <= nearLatestPixels };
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

function TimelineAudit() {
  const client = useQueryClient();
  const [selection, setSelection] = useState(() => client.getQueryData<TimelineSelection>(viewKey) ?? defaultSelection);
  const options = timelineOptions(client, selection);
  const query = useQuery(options);
  const data = accessRevoked(query.error) ? undefined : query.data;
  const [olderError, setOlderError] = useState<unknown>();
  const [loadingOlder, setLoadingOlder] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const positionKey = ['timeline-view', 'position', selection.hours, selection.types] as const;
  const position = useRef<ReadingPosition | null>(client.getQueryData<ReadingPosition>(positionKey) ?? null);
  const filterPosition = useRef<ReadingPosition | null>(null);
  const filterChanging = useRef(false);
  const rendered = useRef(position.current !== null);
  const reentering = useRef(position.current !== null);
  const anchor = useRef<MessageAnchor | undefined>(undefined);
  const olderRequest = useRef<AbortController | null>(null);

  useEffect(() => () => olderRequest.current?.abort(), []);

  useEffect(() => () => {
    // 仅在切换筛选或离开页面时保存位置，避免 onScroll 高频写 QueryCache。
    if (position.current) client.setQueryData(positionKey, position.current);
  }, [client, selection.hours, selection.types]);

  useLayoutEffect(() => {
    const scroll = scrollRef.current;
    const list = listRef.current;
    if (!scroll || !list || !data) return;
    if (reentering.current && position.current) {
      scroll.scrollTop = position.current.top;
      reentering.current = false;
    } else if (filterChanging.current) {
      const saved = filterPosition.current;
      if (saved) scroll.scrollTop = Math.round(saved.ratio * (scroll.scrollHeight - scroll.clientHeight));
      filterChanging.current = false;
    } else if (anchor.current) {
      restoreMessageAnchor(scroll, anchor.current, 'record');
      anchor.current = undefined;
    } else if (!rendered.current || (position.current?.nearLatest && !isReading(list))) {
      scroll.scrollTop = scroll.scrollHeight;
    } else if (position.current) {
      scroll.scrollTop = position.current.top;
    }
    rendered.current = true;
    position.current = readPosition(scroll);
  }, [data]);

  useLayoutEffect(() => {
    const scroll = scrollRef.current;
    const list = listRef.current;
    if (query.isFetching && scroll && list && position.current &&
        (!position.current.nearLatest || isReading(list))) {
      // A moving hours window can remove rows above the reader on a live refresh.
      anchor.current = captureMessageAnchor(scroll, 'record');
    }
  }, [query.isFetching]);

  function select(next: TimelineSelection) {
    if (next.hours === selection.hours && next.types === selection.types) return;
    const scroll = scrollRef.current;
    if (scroll && scroll.scrollHeight > scroll.clientHeight) filterPosition.current = readPosition(scroll);
    if (!rendered.current) filterPosition.current = null;
    filterChanging.current = rendered.current;
    olderRequest.current?.abort();
    setLoadingOlder(false);
    setOlderError(undefined);
    anchor.current = undefined;
    client.setQueryData(viewKey, next);
    void runActiveRequest(() => client.fetchQuery(timelineOptions(client, next))).catch(() => undefined);
    setSelection(next);
  }

  async function loadOlder() {
    if (!data?.next_before_id || olderRequest.current) return;
    const controller = new AbortController();
    olderRequest.current = controller;
    setLoadingOlder(true);
    setOlderError(undefined);
    try {
      await runActiveRequest(() => appendOlderTimeline(client, selection, controller.signal, () => {
        const scroll = scrollRef.current;
        if (scroll) anchor.current = captureMessageAnchor(scroll, 'record');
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
    void runActiveRequest(() => query.refetch());
  }

  const visibleData = accessRevoked(olderError) ? undefined : data;
  const summaries = Object.entries(visibleData?.summary ?? {});
  const error = olderError ?? query.error;
  const busy = query.isFetching || loadingOlder;
  return <ConversationPage fill title="时间线" headingId="console-timeline-title"
    actions={<IconButton icon="refresh" label="刷新时间线" onClick={busy ? undefined : refresh} aria-disabled={busy} />}
    feedRef={scrollRef} feedLabel="时间线记录" busy={busy}
    onScroll={event => {
      position.current = readPosition(event.currentTarget);
      if (query.isFetching && anchor.current) anchor.current = captureMessageAnchor(event.currentTarget, 'record');
    }}
    feed={<Stack>
      {query.isPending && <LoadingDots label="正在读取时间线…" />}
      {visibleData && <>
        {(visibleData.has_more || visibleData.next_before_id !== null) && <Inline justify="center">
          {visibleData.has_more && <IconButton icon="refresh" label="还有新记录，继续同步" size="sm" disabled={busy} onClick={refresh} />}
          {visibleData.next_before_id !== null && <ReceiptAction icon="history" operation="加载更早的记录" label="加载更早的"
            phase={loadingOlder ? 'pending' : 'idle'} loadingLabel="正在读取…" disabled={query.isFetching}
            onClick={() => void loadOlder()} />}
        </Inline>}
        {visibleData.records.length
          ? <EventStream ref={listRef} busy={busy}><TimelineRecords data={visibleData} /></EventStream>
          : <EmptyState title="这个时间范围里没有记录。" />}
        {summaries.length > 0 && <Card aria-labelledby="console-summary-title"><Stack>
          <CardHeading level={2} id="console-summary-title" title="滚动摘要" />
          {summaries.map(([source, text]) => {
            const { title, facts } = summarySource(source);
            return <Stack key={source} gap="xs">
              <CardHeading title={title} />
              {facts && <Facts items={facts} />}
              <Text preserve>{text}</Text>
            </Stack>;
          })}
        </Stack></Card>}
      </>}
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
