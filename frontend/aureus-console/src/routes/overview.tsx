import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from '@tanstack/react-router';
import { apiData } from '../lib/api';
import { queryKeys } from '../lib/query';
import { runActiveRequest, useInitialReadWait } from '../lib/wait';
import { accessRevoked, displayError, eventName, formatRecordTime, readTimeline, refreshTimeline } from './timeline-data';
import type { TimelinePage, TimelineRecord } from './timeline-data';
import { callStatus, durationText, objectEntries, plannerAction } from './timeline-item';
import './console-pages.css';

interface OverviewSnapshot {
  version: string;
  state_text: string;
  thinking: boolean;
  background_images_running?: boolean;
  energy_level: number | null;
  energy_tier: string;
  current_task: string;
  working_memory_capacity: number | null;
  reply_reference: { content: string; time: string; visibility: string; channel: string } | null;
  restart_required: boolean;
  maintenance_paused?: boolean;
}

interface LiveRound {
  id: number;
  calls: Record<string, unknown>[];
  tools: Record<string, unknown>[];
  total_first_token_ms: number | null;
  background_only?: boolean;
  background_images?: BackgroundTrace;
}

interface BackgroundTrace { status: string; image_count: number; duration_ms?: number; reason?: string }

const snapshotKey = [...queryKeys.overview, 'snapshot'] as const;
const recentKey = [...queryKeys.timeline, 'overview-recent'] as const;
const roundKey = [...queryKeys.overview, 'live-round'] as const;
const overviewSampleMs = 10_000;
const liveRoundSampleMs = 1000;
const recentLimit = 60;
const liveRoundTimeoutMs = 5000;
const liveRoundFailureThreshold = 3;

export async function readLiveRound(signal: AbortSignal) {
  const controller = new AbortController();
  const stop = () => controller.abort(signal.reason);
  signal.addEventListener('abort', stop, { once: true });
  if (signal.aborted) stop();
  const timeout = setTimeout(() => controller.abort(new Error('实时读取超时。')), liveRoundTimeoutMs);
  try {
    return await apiData<{ active: boolean; round: LiveRound | null }>('/api/live-round', { signal: controller.signal });
  } finally {
    clearTimeout(timeout);
    signal.removeEventListener('abort', stop);
  }
}

export function latestRound(records: TimelineRecord[], live: LiveRound | null) {
  const incoming = records.filter(record => record.event_type === 'message' && record.actor !== 'me');
  const roundRecords = records.filter(record => record.round_id !== undefined);
  const latest = roundRecords.reduce((latestId, record) => record.event_type === 'background_images'
    ? latestId : Math.max(latestId, record.round_id ?? 0), 0);
  const active = live && !live.background_only && live.id >= latest;
  if (!active) {
    if (!latest) return incoming.length ? { id: null, messages: incoming, events: [] } : null;
    const handled = new Set([latest]);
    for (const event of roundRecords.filter(record => record.round_id === latest)) {
      if (Array.isArray(event.metadata.in_reply_to)) {
        for (const target of event.metadata.in_reply_to) if (typeof target === 'number') handled.add(target);
      }
    }
    const pending = incoming.filter(record => record.id > latest && !handled.has(record.id));
    if (pending.length) return { id: pending[0].id, messages: pending, events: [] };
  }
  const id = active ? live.id : latest;
  const events = roundRecords.filter(record => record.round_id === id);
  const messageIds = new Set([id]);
  for (const event of events) {
    if (Array.isArray(event.metadata.in_reply_to)) {
      for (const target of event.metadata.in_reply_to) if (typeof target === 'number') messageIds.add(target);
    }
  }
  return { id, messages: incoming.filter(record => messageIds.has(record.id)), events };
}

function CallRow({ call, tool = false }: { call: Record<string, unknown>; tool?: boolean }) {
  const name = tool ? plannerAction(String(call.action)) : String(call.label ?? call.organ);
  const elapsed = typeof call.duration_ms === 'number' && !(call.duration_ms === 0 && ['running', 'requested'].includes(String(call.status)))
    ? durationText(call.duration_ms) : '—';
  return <p className="console-flow-call">{[name, call.model, callStatus(String(call.status)), elapsed].filter(Boolean).join(' · ')}
    {typeof call.reason === 'string' && call.reason && `：${call.reason}`}</p>;
}

function BackgroundImages({ trace }: { trace: BackgroundTrace | undefined }) {
  if (!trace?.image_count) return null;
  const statuses: Record<string, string> = { running: '进行中', completed: '已完成', failed: '失败', cancelled: '已取消' };
  return <section className="console-flow-background"><h3>后台图片描述（并行）</h3>
    <p>{trace.image_count} 张 · {statuses[trace.status] ?? '状态未知'}
      {typeof trace.duration_ms === 'number' && ` · ${durationText(trace.duration_ms)}`}</p>
    {trace.reason && <p>{trace.reason}</p>}
  </section>;
}

export function RoundFlow({ records, live }: { records: TimelineRecord[]; live: LiveRound | null }) {
  const round = latestRound(records, live);
  const background = live?.background_images;
  if (!round) return <>
    <p className="console-page-muted">待机中</p>
    <BackgroundImages trace={background} />
  </>;
  const judgments = round.events.filter(record => record.event_type === 'judgment');
  const plans = round.events.filter(record => ['reply_reference', 'reply_declined', 'planning_interrupted'].includes(record.event_type));
  const actions = plans.flatMap(record => objectEntries(record.metadata.actions));
  const references = actions.flatMap(action => typeof action.reference === 'string' && action.reference ? [action.reference] : []);
  const deliveries = round.events.filter(record => ['reply_delivered', 'reply_delivery_failed'].includes(record.event_type));
  const terminal = deliveries.length > 0 || plans.some(record => record.event_type !== 'reply_reference'
    || record.content.startsWith('建议不回复'));
  const measured = [...round.events].reverse().find(record => record.metadata.organ_calls
    || record.metadata.planner_tools || record.metadata.total_first_token_ms !== undefined)?.metadata;
  const liveDetail = live?.id === round.id && !live.background_only ? live : null;
  const calls = liveDetail?.calls ?? objectEntries(measured?.organ_calls);
  const tools = liveDetail?.tools ?? objectEntries(measured?.planner_tools);
  const stage = (call: Record<string, unknown>) => call.organ === 'judge' ? 1 : call.organ === 'planner' ? 2 : 3;
  const messageRows = round.messages.length > 2 ? [round.messages[0], round.messages[round.messages.length - 1]] : round.messages;
  const contents = [
    messageRows.map(record => <p className="console-flow-message" key={record.id}>
      {String(record.metadata.sender_name ?? record.actor_id ?? '对方')}：{Array.from(record.content).slice(0, 160).join('')}
      {Array.from(record.content).length > 160 && '…'}</p>),
    judgments.map(record => <p key={record.id}>{record.content}</p>),
    plans.map(record => <div key={record.id}><p>{record.content}</p>
      {objectEntries(record.metadata.actions).map((action, index) => <p key={index}>
        {plannerAction(String(action.action))} · {callStatus(String(action.status))}
        {typeof action.reason === 'string' && `：${action.reason}`}</p>)}
    </div>),
    references.map((reference, index) => <p key={index}>{reference}</p>),
    deliveries.map(record => <p key={record.id}>{record.event_type === 'reply_delivered' ? '已送达' : record.content}</p>),
  ];
  const lastContent = contents.reduce((latest, content, index) => content.length ? index : latest, -1);
  const lastStarted = Math.max(lastContent, ...calls.map(stage), tools.length ? 2 : -1);
  const runningCalls = calls.filter(call => ['running', 'requested'].includes(String(call.status)));
  const ongoing = Math.max(-1, ...runningCalls.map(stage), tools.some(tool => ['running', 'requested'].includes(String(tool.status))) ? 2 : -1);
  const active = terminal ? -1 : ongoing >= 0 ? ongoing : Math.min(lastStarted + 1, 4);
  const total = liveDetail?.total_first_token_ms ?? measured?.total_first_token_ms;
  const completedBackground = [...round.events].reverse().find(record => record.event_type === 'background_images')?.metadata.background_images;
  const backgroundTrace = completedBackground && typeof completedBackground === 'object'
    ? completedBackground as BackgroundTrace : background;
  const failed = deliveries.some(record => record.event_type === 'reply_delivery_failed');
  return <>
    <p className="console-page-muted">{round.id ? `轮次 #${round.id}` : '当前来信'}</p>
    {round.messages.length > 2 && <p className="console-page-muted">本轮共 {round.messages.length} 条来信</p>}
    <ol className="console-overview-flow">
      {['收到消息', '判断', '规划', '回复建议', '投递'].map((label, index) => {
        const stageCalls = calls.filter(call => stage(call) === index);
        const stageTools = index === 2 ? tools : [];
        const present = contents[index].length > 0 || stageCalls.length > 0 || stageTools.length > 0;
        return <li key={label} data-state={index === 4 && failed ? 'failed' : active === index ? 'running' : present ? 'done' : 'skipped'}>
          <strong>{label}</strong><div>{contents[index]}
            {stageCalls.map((call, position) => <CallRow call={call} key={position} />)}
            {stageTools.map((call, position) => <CallRow call={call} tool key={position} />)}
            {!present && <p>{active === index ? '进行中' : index <= lastStarted || terminal ? '跳过' : '尚未开始'}</p>}
          </div>
        </li>;
      })}
    </ol>
    {terminal && !calls.length && !tools.length && <p className="console-page-muted">没有调用记录</p>}
    <p className="console-flow-total">本轮总用时 · {failed ? '未送达' : typeof total === 'number' ? durationText(total)
      : !terminal && (liveDetail || !round.events.length) ? '进行中' : '—'}</p>
    <BackgroundImages trace={backgroundTrace} />
  </>;
}

export default function Overview() {
  const client = useQueryClient();
  const [powerNotice, setPowerNotice] = useState('');
  const [liveFailures, setLiveFailures] = useState(0);
  const snapshot = useQuery({ queryKey: snapshotKey, queryFn: ({ signal }) => apiData<OverviewSnapshot>('/api/overview', { signal }),
    refetchInterval: overviewSampleMs });
  const recent = useQuery({ queryKey: recentKey, queryFn: async ({ signal }) => {
    const cached = client.getQueryData<TimelinePage>(recentKey);
    const page = cached && !accessRevoked(client.getQueryState(recentKey)?.error)
      ? await refreshTimeline(cached, 24, recentLimit, signal) : await readTimeline(24, recentLimit, signal);
    return { ...page, records: page.records.slice(-recentLimit) };
  }, refetchInterval: overviewSampleMs });
  const data = accessRevoked(snapshot.error) ? undefined : snapshot.data;
  useInitialReadWait(snapshot.isFetching || recent.isFetching, data !== undefined && recent.data !== undefined);
  const traceActive = Boolean(data && !data.maintenance_paused && (data.thinking || data.background_images_running));
  const live = useQuery({ queryKey: roundKey,
    queryFn: ({ signal }) => readLiveRound(signal), enabled: traceActive, staleTime: 0,
    refetchInterval: query => traceActive && !accessRevoked(query.state.error) && query.state.data?.active !== false
      ? liveRoundSampleMs : false });
  useEffect(() => {
    setLiveFailures(previous => live.error ? previous + 1 : 0);
  }, [live.errorUpdatedAt, live.dataUpdatedAt, live.error]);
  useEffect(() => {
    if (!traceActive) {
      setLiveFailures(0);
      void client.cancelQueries({ queryKey: roundKey, exact: true });
    }
  }, [client, traceActive]);
  const power = useMutation({
    mutationFn: (paused: boolean) => runActiveRequest(() => apiData<{ maintenance_paused: boolean }>(
      `/api/power/${paused ? 'start' : 'stop'}`, { method: 'POST' }), 'save'),
    onMutate: () => setPowerNotice(''),
    onSuccess: result => {
      client.setQueryData<OverviewSnapshot>(snapshotKey, previous => previous && { ...previous, ...result });
      setPowerNotice(result.maintenance_paused ? '已关机' : '已开机');
      void client.invalidateQueries({ queryKey: snapshotKey });
    },
    onError: async error => {
      if (!accessRevoked(error)) return;
      const query = client.getQueryCache().find({ queryKey: snapshotKey, exact: true });
      await client.cancelQueries({ queryKey: snapshotKey, exact: true });
      if (query && client.getQueryCache().find({ queryKey: snapshotKey, exact: true }) === query) {
        query.setState({ data: undefined, dataUpdatedAt: 0, error, status: 'error' });
      }
    },
  });
  const visible = accessRevoked(power.error) ? undefined : data;
  const records = accessRevoked(recent.error) ? undefined : recent.data?.records;
  const state = visible?.maintenance_paused ? '已关机' : visible?.thinking ? '正在想' : visible ? '空闲' : '状态未知';
  const stateLines = visible?.state_text.split('\n').map(line => line.trim()).filter(Boolean) ?? [];
  const percent = visible?.energy_level === null ? null : visible?.energy_level === undefined ? undefined : Math.round(visible.energy_level * 100);
  function refresh() {
    void runActiveRequest(() => Promise.all([snapshot.refetch(), recent.refetch()]));
  }
  return <section className="console-overview-page" aria-labelledby="console-overview-title">
    <header className="console-page-header"><div><h1 id="console-overview-title">总览</h1>
      {visible?.version && <span className="console-page-muted">V{visible.version}</span>}</div>
      <button className="console-page-button" type="button" onClick={refresh} disabled={snapshot.isFetching}>刷新总览</button>
    </header>
    {visible?.restart_required && <p className="console-page-banner">配置已修改，重启后生效。</p>}
    {Boolean(snapshot.error || power.error) && <div className="console-page-error" role="alert">
      <p>{displayError(power.error ?? snapshot.error)}</p><button className="console-page-button" type="button" onClick={refresh}>重试</button>
    </div>}
    <div className="console-overview-grid">
      <article className="console-page-card console-overview-status"><h2>运行状态</h2>
        <div className="console-overview-readout" data-state={visible?.thinking ? 'thinking' : 'idle'} role="status">{state}</div>
        <p>当前任务 <strong>{visible?.maintenance_paused ? '—' : visible ? visible.current_task || '待机' : '—'}</strong></p>
        {typeof visible?.maintenance_paused === 'boolean' && <button className="console-page-button" type="button"
          disabled={power.isPending} onClick={() => power.mutate(visible.maintenance_paused!)}>
          {power.isPending ? '正在操作…' : visible.maintenance_paused ? '开机' : '关机'}</button>}
        {powerNotice && <p role="status">{powerNotice}</p>}
        {snapshot.isPending && <p role="status">正在读取运行状态…</p>}
      </article>
      {visible && <>
        <article className="console-page-card"><h2>精力</h2>
          <div className="console-overview-readout">{percent === null ? '不限' : `${percent}%`}</div>
          {visible.energy_tier && percent !== null && <p>{visible.energy_tier}档</p>}
          {percent !== null && percent !== undefined && <meter className="console-overview-energy" min={0} max={100} value={percent}
            aria-label="精力">{percent}%</meter>}
        </article>
        <article className="console-page-card"><h2>状态摘要</h2>
          {stateLines.slice(0, 3).map((line, index) => <p className="console-record-content" key={index}>{line}</p>)}
          {!stateLines.length && <p className="console-page-muted">暂无状态记录</p>}
          {stateLines.length > 3 && <details><summary>更多状态（{stateLines.length - 3}）</summary>
            {stateLines.slice(3).map((line, index) => <p key={index}>{line}</p>)}</details>}
        </article>
      </>}
      <article className="console-page-card console-overview-calls"><div className="console-page-card-heading"><h2>调用详情</h2>
        <span className="console-page-muted">最新一轮</span></div>
        {recent.isPending && <p role="status">正在读取活动…</p>}
        {recent.error && <p role="alert">{displayError(recent.error)}</p>}
        {traceActive && live.error && (accessRevoked(live.error) || liveFailures >= liveRoundFailureThreshold)
          && <p role="alert">调用详情暂时无法更新：{displayError(live.error)}</p>}
        {records && <RoundFlow records={records} live={traceActive && !accessRevoked(live.error) && live.data?.active ? live.data.round : null} />}
      </article>
      <article className="console-page-card"><div className="console-page-card-heading"><h2>最近动态</h2><span className="console-page-muted">近 24 小时</span></div>
        {recent.isPending && <p role="status">正在读取动态…</p>}
        {recent.error && <p role="alert">{displayError(recent.error)}</p>}
        {records && (records.length ? <ul className="console-overview-recent">{records.slice(-3).reverse().map(record => <li key={record.id}>
          <span>{eventName(record)}</span><time dateTime={record.time}>{formatRecordTime(record.time)}</time>
        </li>)}</ul> : <p className="console-page-muted">近 24 小时没有动态</p>)}
      </article>
    </div>
    <nav className="console-overview-links" aria-label="常用页面">
      <a className="console-page-card" href="/legacy#chat">私聊 <span aria-hidden="true">↗</span></a>
      <a className="console-page-card" href="/legacy#monitor">内部状态 <span aria-hidden="true">↗</span></a>
      <Link className="console-page-card" to="/timeline">时间线 <span aria-hidden="true">→</span></Link>
      <a className="console-page-card" href="/legacy#persona">人设 <span aria-hidden="true">↗</span></a>
    </nav>
  </section>;
}
