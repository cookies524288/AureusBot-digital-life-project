import { Fragment, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { runActiveRequest, useInitialReadWait } from '../lib/wait';
import { accessRevoked, displayError, summarySource, timelineFilters } from './timeline-data';
import type { TimelinePage } from './timeline-data';
import { TimelineItem } from './timeline-item';
import { appendOlderTimeline, timelineOptions } from './timeline-query';
import type { TimelineSelection } from './timeline-query';
import './console-pages.css';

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
  return data.records.map((record, index) => {
    const context = boundary !== null && record.id >= boundary;
    const divider = context && index > 0 && boundary !== null && data.records[index - 1].id < boundary;
    const roundHeading = record.round_id !== undefined && !rounds.has(record.round_id);
    if (record.round_id !== undefined) rounds.add(record.round_id);
    const feedbackId = record.recall_feedback_reply_id ?? (record.recall_feedback_available ? record.id : null);
    const showFeedback = feedbackId !== null && !feedback.has(feedbackId);
    if (feedbackId !== null) feedback.add(feedbackId);
    return <Fragment key={record.id}>
      {divider && <p className="console-timeline-boundary">{workingMemory
        ? `↑ 较早经历  ↓ 近期焦点（最多 ${limit} 条经历）`
        : `↑ 历史（不会带上）  ↓ 当前上下文（回复时会带上最近 ${limit} 条对话）`}</p>}
      {roundHeading && <h2 className="console-timeline-round">对话轮次 #{record.round_id}</h2>}
      <TimelineItem record={record} inContext={context} feedbackId={showFeedback ? feedbackId : null} />
    </Fragment>;
  });
}

export default function Timeline() {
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
    <header className="console-page-header"><h1 id="console-timeline-title">时间线</h1>
      <button className="console-page-button" type="button" onClick={refresh} disabled={query.isFetching}>刷新时间线</button>
    </header>
    <div className="console-timeline-scroll" ref={scrollRef} tabIndex={0} aria-label="时间线记录" role="region"
      onScroll={event => {
        position.current = readPosition(event.currentTarget);
        client.setQueryData(positionKey, position.current);
      }}>
      {Boolean(query.error || olderError) && <div className="console-page-error" role="alert">
        <p>{displayError(olderError ?? query.error)}</p>
        <button className="console-page-button" type="button" onClick={olderError && data ? () => void loadOlder() : refresh}
          disabled={query.isFetching || loadingOlder}>重试</button>
      </div>}
      {query.isPending && <p className="console-page-empty" role="status">正在读取时间线…</p>}
      {visibleData && <>
        <div className="console-timeline-more">{visibleData.next_before_id !== null && <button className="console-page-button"
          type="button" onClick={() => void loadOlder()} disabled={loadingOlder || query.isFetching}>
          {loadingOlder ? '正在读取更早的记录…' : '加载更早的'}</button>}</div>
        <div className="console-page-card console-timeline-list" ref={listRef} aria-busy={query.isFetching || loadingOlder}>
          {visibleData.records.length ? <TimelineRecords data={visibleData} /> : <p className="console-page-empty">这个时间范围里没有记录。</p>}
        </div>
        <section className="console-page-card console-summary-card" aria-labelledby="console-summary-title">
          <h2 id="console-summary-title">滚动摘要</h2>
          {Object.entries(visibleData.summary).length ? Object.entries(visibleData.summary).map(([source, text]) =>
            <div key={source}><h3>{summarySource(source)}</h3><p className="console-record-content">{text}</p></div>)
            : <p className="console-page-muted">暂无滚动摘要。</p>}
        </section>
      </>}
    </div>
    <div className="console-timeline-toolbar">
      <label><span className="console-visually-hidden">时间范围</span><select value={selection.hours} aria-label="时间范围"
        onChange={event => select({ ...selection, hours: Number(event.target.value) })}>
        {ranges.map(([hours, label]) => <option value={hours} key={hours}>{label}</option>)}
      </select></label>
      <div className="console-page-controls" role="group" aria-label="事件筛选">
        {timelineFilters.map(([label, types]) => <button className="console-page-button console-filter" type="button"
          key={label} aria-pressed={types === selection.types} onClick={() => select({ ...selection, types })}>{label}</button>)}
      </div>
    </div>
  </section>;
}
