import { Button, IconButton, ButtonGroup, Card, EmptyState, ScrollEdge, Select } from '../ui'
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useLocation } from '@tanstack/react-router';
import { runActiveRequest, useInitialReadWait } from '../lib/wait';
import { accessRevoked, displayError, readMemoryRecord, summarySource, timelineFilters } from './timeline-data';
import type { TimelinePage } from './timeline-data';
import { TimelineItem } from './timeline-item';
import { appendOlderTimeline, timelineOptions } from './timeline-query';
import type { TimelineSelection } from './timeline-query';
import './console-pages.css';
import './timeline-chat-controls.css';
import './timeline.css';

const nearLatestPixels = 64;
const ranges = [[1, '最近 1 小时'], [6, '最近 6 小时'], [24, '最近 24 小时'],
  [72, '最近 3 天'], [168, '最近 7 天'], [720, '最近 30 天']] as const;

interface ReadingPosition { top: number; ratio: number; nearLatest: boolean }
interface ListAnchor { id: string; offset: number }

const defaultSelection: TimelineSelection = { hours: 24, types: '' };
const viewKey = ['timeline-view'] as const;

function readPosition(scroll: HTMLElement): ReadingPosition {
  const range = scroll.scrollHeight - scroll.clientHeight;
  return { top: scroll.scrollTop, ratio: range > 0 ? scroll.scrollTop / range : 0, nearLatest: range - scroll.scrollTop <= nearLatestPixels };
}

function readAnchor(scroll: HTMLElement): ListAnchor | null {
  const viewportTop = scroll.getBoundingClientRect().top;
  for (const row of scroll.querySelectorAll<HTMLElement>('[data-record-id]')) {
    const bounds = row.getBoundingClientRect();
    if (bounds.bottom > viewportTop && row.dataset.recordId) return { id: row.dataset.recordId, offset: bounds.top - viewportTop };
  }
  return null;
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
    if (divider) rows.push(<p key="boundary" className="console-timeline-boundary">{workingMemory
        ? `↑ 较早经历  ↓ 近期焦点（最多 ${limit} 条经历）`
        : `↑ 历史（不会带上）  ↓ 当前上下文（回复时会带上最近 ${limit} 条对话）`}</p>);
    const item = <TimelineItem key={record.id} record={record} inContext={context} feedbackId={showFeedback ? feedbackId : null} />;
    if (!record.round_id) { rows.push(item); return; }
    const key = `round-${record.round_id}-${context}`;
    let group = groups.get(key);
    if (!group) {
      const title = `对话轮次 #${record.round_id}`;
      group = [];
      if (!rounds.has(record.round_id)) group.push(<h2 key="title">{title}</h2>);
      rounds.add(record.round_id);
      groups.set(key, group);
      rows.push(<section key={key} className="console-timeline-round-group" aria-label={title}>{group}</section>);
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
  return <section className="console-timeline-page" aria-labelledby="source-title">
    <header className="console-page-header"><div className="console-timeline-header-inner">
      <h1 id="source-title">时间线原件</h1><Link to="/timeline">浏览时间线</Link>
    </div></header>
    <ScrollEdge fill className="console-timeline-viewport"><div className="console-timeline-scroll" tabIndex={0}>
      {!valid || accessRevoked(result.error) ? <p role="status">原件已不可用，或当前无权查看。</p>
        : result.error ? <div role="alert">原件读取失败。<Button onClick={() => void result.refetch()}>重试</Button></div>
          : !result.data ? <p role="status">正在读取原件…</p> : <>
            <p>这里显示的是时间线事件。观察页的近期经历还会标明入选原因和行动结果。</p>
            <Card className="console-timeline-list"><TimelineItem record={result.data} inContext={false} feedbackId={null} /></Card>
          </>}
      <Link to="/monitor">返回观察页</Link>
    </div></ScrollEdge>
  </section>;
}

function TimelineAudit() {
  const client = useQueryClient();
  const [selection, setSelection] = useState(() => client.getQueryData<TimelineSelection>(viewKey) ?? defaultSelection);
  const options = timelineOptions(client, selection);
  const query = useQuery(options);
  const data = accessRevoked(query.error) ? undefined : query.data;
  useInitialReadWait(query.isFetching, data !== undefined);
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
  const anchor = useRef<ListAnchor | null>(null);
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
      const row = list.querySelector<HTMLElement>(`[data-record-id="${anchor.current.id}"]`);
      if (row) scroll.scrollTop += row.getBoundingClientRect().top - scroll.getBoundingClientRect().top - anchor.current.offset;
      anchor.current = null;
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
      anchor.current = readAnchor(scroll);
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
    anchor.current = null;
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
        if (scroll) anchor.current = readAnchor(scroll);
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
  return <section className="console-timeline-page" aria-labelledby="console-timeline-title">
    <header className="console-page-header"><div className="console-timeline-header-inner">
      <h1 id="console-timeline-title">时间线</h1>
      <IconButton icon="refresh" label="刷新时间线" onClick={refresh} disabled={query.isFetching} />
    </div>
    </header>
    <ScrollEdge fill className="console-timeline-viewport"><div className="console-timeline-scroll" ref={scrollRef} tabIndex={0} aria-label="时间线记录" role="region"
      onScroll={event => {
        position.current = readPosition(event.currentTarget);
        if (query.isFetching && anchor.current) anchor.current = readAnchor(event.currentTarget);
      }}>
      {Boolean(query.error || olderError) && <div className="console-page-error" role="alert">
        <p>{displayError(olderError ?? query.error)}</p>
        <Button size="sm" type="button" onClick={olderError && data ? () => void loadOlder() : refresh}
          disabled={query.isFetching || loadingOlder}>重试</Button>
      </div>}
      {query.isPending && <EmptyState compact role="status" title="正在读取时间线…" />}
      {visibleData?.has_more && <Button size="sm" disabled={query.isFetching} onClick={refresh}>
        还有新记录，继续同步
      </Button>}
      {visibleData && <>
        <div className="console-timeline-more">{visibleData.next_before_id !== null && <Button size="sm"
          type="button" onClick={() => void loadOlder()} disabled={loadingOlder || query.isFetching}>
          {loadingOlder ? '正在读取更早的记录…' : '加载更早的'}</Button>}</div>
        <Card className="console-timeline-list" ref={listRef} aria-busy={query.isFetching || loadingOlder}>
          {visibleData.records.length ? <TimelineRecords data={visibleData} /> : <EmptyState title="这个时间范围里没有记录。" />}
        </Card>
        <Card className="console-summary-card" aria-labelledby="console-summary-title">
          <h2 id="console-summary-title">滚动摘要</h2>
          {Object.entries(visibleData.summary).length ? Object.entries(visibleData.summary).map(([source, text]) =>
            <div key={source}><h3>{summarySource(source)}</h3><p className="console-record-content">{text}</p></div>)
            : <p className="console-page-muted">暂无滚动摘要。</p>}
        </Card>
      </>}
    </div></ScrollEdge>
    <div className="console-timeline-toolbar"><div className="console-timeline-toolbar-inner">
      <Select value={selection.hours} aria-label="时间范围"
        onChange={event => select({ ...selection, hours: Number(event.target.value) })}>
        {ranges.map(([hours, label]) => <option value={hours} key={hours}>{label}</option>)}
      </Select>
      <ButtonGroup className="console-page-controls" aria-label="事件筛选">
        {timelineFilters.map(([label, types]) => <button className="ui-tab console-filter" type="button"
          key={label} aria-pressed={types === selection.types} onClick={() => select({ ...selection, types })}>{label}</button>)}
      </ButtonGroup></div>
    </div>
  </section>;
}
