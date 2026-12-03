import { useEffect, useRef, useState, type ReactNode } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from '@tanstack/react-router';
import { ThemeToggle } from '../Shell';
import { ShellIcon } from '../shell-icons';
import { OverviewTile, StatusEmitter, useOverviewTilt } from './overview-motion';
import { apiData } from '../lib/api';
import { queryKeys } from '../lib/query';
import { runActiveRequest, useInitialReadWait } from '../lib/wait';
import { accessRevoked, displayError, eventName, formatRecordTime, readTimeline, refreshTimeline } from './timeline-data';
import type { TimelinePage, TimelineRecord } from './timeline-data';
import { callStatus, durationText, objectEntries, plannerAction } from './timeline-item';
import './console-pages.css';
import './overview.css';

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
  suggestion?: SuggestionSnapshot | null;
  total_first_token_ms: number | null;
  background_only?: boolean;
  background_images?: BackgroundTrace;
}

interface BackgroundTrace { status: string; image_count: number; duration_ms?: number; reason?: string }

interface SuggestionSnapshot {
  should_reply: boolean;
  intent: string;
  reason: string;
  reply_reference: string;
  length: string | null;
}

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

const flowStages = [
  '收到消息', '判断', '规划', '回复建议', '向量召回', '表达选择', '生成回复', '其它', '投递',
] as const;

function callStage(call: Record<string, unknown>, tool: boolean): number {
  if (tool) return 2;
  const organ = String(call.organ ?? '');
  const label = String(call.label ?? '').toLowerCase();
  if (organ === 'judge') return 1;
  if (organ === 'planner') return 2;
  if (organ.toLowerCase().includes('embedding') || label.includes('embedding') || label.includes('向量')) return 4;
  if (label === '表达选择' || (organ === 'fast_model' && call.task === 'expression_selection')) return 5;
  if (organ === 'replyer' || label === '分段' || (organ === 'fast_model' && call.task === 'reply_segments')) return 6;
  return 7;
}

function callDuration(milliseconds: number): string {
  return milliseconds < 50 ? '<0.1 秒' : `${(milliseconds / 1000).toFixed(1)} 秒`;
}

function CallRow({ call, tool = false, stage }: { call: Record<string, unknown>; tool?: boolean; stage: number }) {
  const rawName = tool ? plannerAction(String(call.action)) : String(call.label ?? call.organ);
  const name = rawName === flowStages[stage] ? '' : rawName;
  const model = typeof call.model === 'string' ? call.model : '';
  const status = String(call.status ?? '');
  const running = status === 'running';
  const waiting = status === 'requested';
  const terminalStatus = ['failed', 'rejected', 'not_run'].includes(status);
  const duration = typeof call.duration_ms === 'number' ? callDuration(call.duration_ms) : '';
  const reason = typeof call.reason === 'string' ? call.reason : '';
  const timer = terminalStatus
    ? [callStatus(status), duration, reason].filter(Boolean).join(' · ')
    : waiting
      ? '等待中'
      : running
        ? (duration || '进行中')
        : (duration || '—');
  return <div className="console-flow-call">
    {(name || model) && <p className="console-flow-call-title">{[name, model].filter(Boolean).join(' · ')}</p>}
    <p className="console-flow-call-timer">{timer}
      {(running || waiting) && <span className="console-flow-cursor" aria-hidden="true">▋</span>}
    </p>
  </div>;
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

const referencePrefix = '回复信息参考：';
const suggestionField = /^(?:建议回复：|建议不回复$|依据：|回复信息参考：|建议篇幅：)/;

function historicalSuggestion(record: TimelineRecord) {
  const lines = record.content.split('\n');
  const shown = new Set(lines.flatMap((line, index) => {
    if (!line.startsWith(referencePrefix)) return [];
    const nextField = lines.findIndex((candidate, position) => position > index && suggestionField.test(candidate));
    return [lines.slice(index, nextField < 0 ? undefined : nextField).join('\n')];
  }));
  for (const action of objectEntries(record.metadata.actions)) {
    if (typeof action.reference !== 'string' || !action.reference) continue;
    const field = `${referencePrefix}${action.reference}`;
    if (shown.has(field)) continue;
    shown.add(field);
    lines.push(field);
  }
  return lines.map((line, index) => <p key={`${record.id}-${index}`}>{line}</p>);
}

export function RoundFlow({ records, live, idle }: { records: TimelineRecord[]; live: LiveRound | null; idle?: ReactNode }) {
  const round = latestRound(records, live);
  const background = live?.background_images;
  if (!round) return <>
    {idle ?? <p className="console-page-muted">待机中</p>}
    <BackgroundImages trace={background} />
  </>;
  const judgments = round.events.filter(record => record.event_type === 'judgment');
  const plans = round.events.filter(record => ['reply_reference', 'reply_declined', 'planning_interrupted'].includes(record.event_type));
  const suggestions = plans.filter(record => record.event_type === 'reply_reference');
  const planningOutcomes = plans.filter(record => record.event_type !== 'reply_reference');
  const deliveries = round.events.filter(record => ['reply_delivered', 'reply_delivery_failed'].includes(record.event_type));
  const liveDetail = live?.id === round.id && !live.background_only ? live : null;
  const terminal = deliveries.length > 0 || planningOutcomes.length > 0
    || suggestions.some(record => record.content.startsWith('建议不回复'));
  const measured = [...round.events].reverse().find(record => record.metadata.organ_calls
    || record.metadata.planner_tools || record.metadata.total_first_token_ms !== undefined)?.metadata;
  const calls = liveDetail?.calls ?? objectEntries(measured?.organ_calls);
  const tools = liveDetail?.tools ?? objectEntries(measured?.planner_tools);
  const messageRows = round.messages.length > 2 ? [round.messages[0], round.messages[round.messages.length - 1]] : round.messages;
  const planningContent = [
    ...planningOutcomes.map(record => <p key={record.id}>{record.content}</p>),
    ...plans.flatMap(record => objectEntries(record.metadata.actions).map((action, index) => {
      const status = String(action.status);
      const state = ['failed', 'rejected', 'not_run'].includes(status) ? ` · ${callStatus(status)}` : '';
      return <p key={`${record.id}-${index}`}>{plannerAction(String(action.action))}{state}
        {typeof action.reason === 'string' && action.reason && `：${action.reason}`}</p>;
    })),
  ];
  const eventContents = [
    messageRows.map(record => <p className="console-flow-message" key={record.id}>
      {String(record.metadata.sender_name ?? record.actor_id ?? '对方')}：{Array.from(record.content).slice(0, 160).join('')}
      {Array.from(record.content).length > 160 && '…'}</p>),
    judgments.map(record => <p key={record.id}>{record.content}</p>),
    planningContent,
    [], [], [], [], [],
    deliveries.map(record => <p key={record.id}>{record.event_type === 'reply_delivered' ? '已送达' : record.content}</p>),
  ];
  const liveSuggestion = liveDetail?.suggestion ?? null;
  const suggestionContent = liveSuggestion
    ? [
      <p key="reply">{liveSuggestion.should_reply ? `建议回复${liveSuggestion.intent ? `：${liveSuggestion.intent}` : ''}` : '建议不回复'}</p>,
      ...(liveSuggestion.reason ? [<p key="reason">依据：{liveSuggestion.reason}</p>] : []),
      ...(liveSuggestion.reply_reference ? [<p key="reference">回复信息参考：{liveSuggestion.reply_reference}</p>] : []),
      ...(liveSuggestion.length ? [<p key="length">建议篇幅：{liveSuggestion.length}</p>] : []),
    ]
    : suggestions.slice(-1).flatMap(historicalSuggestion);
  const contents = [eventContents[0], eventContents[1], eventContents[2], suggestionContent,
    eventContents[4], eventContents[5], eventContents[6], eventContents[7], eventContents[8]];
  const lastContent = contents.reduce((latest, content, index) => content.length ? index : latest, -1);
  const callStages = calls.map(call => callStage(call, false));
  const toolStages = tools.map(() => 2);
  const lastStarted = Math.max(lastContent, ...callStages, ...toolStages, -1);
  const runningCalls = calls.filter(call => ['running', 'requested'].includes(String(call.status)));
  const ongoing = Math.max(-1, ...runningCalls.map(call => callStage(call, false)),
    tools.some(tool => ['running', 'requested'].includes(String(tool.status))) ? 2 : -1);
  const active = terminal ? -1 : ongoing >= 0 ? ongoing : liveDetail ? Math.min(lastStarted + 1, flowStages.length - 1) : -1;
  const total = liveDetail?.total_first_token_ms ?? measured?.total_first_token_ms;
  const completedBackground = [...round.events].reverse().find(record => record.event_type === 'background_images')?.metadata.background_images;
  const backgroundTrace = completedBackground && typeof completedBackground === 'object'
    ? completedBackground as BackgroundTrace : background;
  const failed = deliveries.some(record => record.event_type === 'reply_delivery_failed');
  return <>
    <p className="console-page-muted">{round.id ? `轮次 #${round.id}` : '当前来信'}</p>
    {round.messages.length > 2 && <p className="console-page-muted">本轮共 {round.messages.length} 条来信</p>}
    <ol className="console-overview-flow">
      {flowStages.map((label, index) => {
        const stageCalls = calls.filter(call => callStage(call, false) === index);
        const stageTools = index === 2 ? tools : [];
        const present = contents[index].length > 0 || stageCalls.length > 0 || stageTools.length > 0;
        if (!present && active !== index) return null;
        return <li key={label} data-state={index === 8 && failed ? 'failed' : active === index ? 'running' : present ? 'done' : 'skipped'}>
          <strong>{label}</strong><div>{contents[index]}
            {stageCalls.map((call, position) => <CallRow call={call} stage={index} key={position} />)}
            {stageTools.map((call, position) => <CallRow call={call} stage={index} tool key={position} />)}
            {!present && active === index && <p className="console-flow-stage-waiting">进行中<span className="console-flow-cursor" aria-hidden="true">▋</span></p>}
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
  const page = useRef<HTMLElement>(null);
  useOverviewTilt(page);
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
  const signal = visible?.maintenance_paused ? 'paused' : visible?.thinking === true ? 'thinking' : visible?.thinking === false ? 'idle' : 'unknown';
  const state = { paused: '已关机', thinking: '正在想', idle: '空闲', unknown: '状态未知' }[signal];
  const powerLabel = visible?.maintenance_paused ? '开机' : '关机';
  const stateLines = visible?.state_text.split('\n').map(line => line.trim()).filter(Boolean) ?? [];
  const percent = visible?.energy_level === null ? null : visible?.energy_level === undefined ? undefined : Math.round(visible.energy_level * 100);
  function refresh() {
    void runActiveRequest(() => Promise.all([snapshot.refetch(), recent.refetch()]));
  }
  return <section ref={page} className="console-overview-page" aria-labelledby="console-overview-title">
    <header className="ov-head"><div><h1 id="console-overview-title">总览</h1>
      <div className="ov-meta">
        {visible && <time>{new Date().toLocaleDateString('zh-CN', { year: 'numeric', month: 'long', day: 'numeric', weekday: 'long' })}</time>}
        {visible?.version && <details className="ov-about"><summary>关于</summary><span>AUREUS V{visible.version}</span></details>}
      </div></div>
      <div className="ov-controls">{typeof visible?.maintenance_paused === 'boolean' && <button type="button" title={powerLabel} aria-label={powerLabel}
        disabled={power.isPending} onClick={() => power.mutate(visible.maintenance_paused!)}><ShellIcon name="power" /></button>}
        <ThemeToggle /></div>
    </header>
    {visible?.restart_required && <p className="console-page-banner">配置已修改，重启后生效。</p>}
    {Boolean(snapshot.error || power.error) && <div className="console-page-error" role="alert">
      <p>{displayError(power.error ?? snapshot.error)}</p><button className="console-page-button" type="button" onClick={refresh}>重试</button>
    </div>}
    <div className="ov-grid">
      <OverviewTile><div className="ov-status-body"><StatusEmitter state={signal} /><div><h2 className="ov-label">运行状态</h2>
        <div className="ov-readout" role="status" aria-atomic="true">{state}</div></div></div>
        <div className="ov-task"><span>当前任务</span><strong>{visible?.maintenance_paused ? '—' : visible ? visible.current_task || '待机' : '—'}</strong></div>
        {powerNotice && <p role="status">{powerNotice}</p>}
        {snapshot.isPending && <p role="status">正在读取运行状态…</p>}
      </OverviewTile>
      {visible && <>
        <OverviewTile className="ov-energy"><h2 className="ov-label"><ShellIcon name="zap" />精力</h2>
          <div className="ov-energy-line"><strong className="ov-readout">{percent == null ? '不限' : `${percent}%`}</strong>
            {visible.energy_tier && percent != null && <span className="ov-period">{visible.energy_tier}档</span>}</div>
          <div className={percent == null ? 'ov-gauge unlimited' : 'ov-gauge'} role={percent == null ? undefined : 'meter'}
            aria-hidden={percent == null || undefined} aria-label="精力" aria-valuenow={percent ?? undefined} aria-valuemin={0} aria-valuemax={100}>
            <div className="ov-cells"><i style={{ width: `${percent ?? 0}%` }} /></div></div>
        </OverviewTile>
        <OverviewTile><div className="ov-card-head"><h2 className="ov-label"><ShellIcon name="pulse" />状态摘要</h2></div>
          <div className="ov-state">{stateLines.slice(0, 3).map((line, index) => <p key={index}>{line}</p>)}
          {!stateLines.length && <p className="ov-empty">暂无状态记录</p>}
          {stateLines.length > 3 && <details><summary>更多状态（{stateLines.length - 3}）</summary>
            {stateLines.slice(3).map((line, index) => <p key={index}>{line}</p>)}</details>}</div>
        </OverviewTile>
      </>}
      <OverviewTile><div className="ov-card-head"><h2 className="ov-label"><ShellIcon name="callDetail" />调用详情</h2>
        <span className="ov-period">最新一轮</span></div><div className="ov-call-body">
        {recent.isPending && <p role="status">正在读取活动…</p>}
        {recent.error && <p role="alert">{displayError(recent.error)}</p>}
        {traceActive && live.error && (accessRevoked(live.error) || liveFailures >= liveRoundFailureThreshold)
          && <p role="alert">调用详情暂时无法更新：{displayError(live.error)}</p>}
        {records && <RoundFlow records={records} live={traceActive && !accessRevoked(live.error) && live.data?.active ? live.data.round : null} />}
      </div></OverviewTile>
      <OverviewTile><div className="ov-card-head"><h2 className="ov-label"><ShellIcon name="timeline" />最近动态</h2><span className="ov-period">近 24 小时
        <button className="ov-refresh" type="button" aria-label="刷新总览" title="刷新总览" onClick={refresh} disabled={snapshot.isFetching}><ShellIcon name="refresh" /></button></span></div>
        {recent.isPending && <p role="status">正在读取动态…</p>}
        {recent.error && <p role="alert">{displayError(recent.error)}</p>}
        {records && (records.length ? <ul className="ov-activity">{records.slice(-3).reverse().map(record => <li key={record.id}>
          <span>{eventName(record)}</span><time dateTime={record.time}>{formatRecordTime(record.time)}</time>
        </li>)}</ul> : <p className="ov-empty">近 24 小时没有动态</p>)}
      </OverviewTile>
      <nav className="ov-links" aria-label="常用页面">
        {([['/chat', 'chat', '私聊'], ['/monitor', 'pulse', '内部状态'], ['/timeline', 'timeline', '时间线'], ['/persona', 'persona', '人设']] as const)
          .map(([to, icon, label]) => <Link key={to} className="ov-slot ov-link" to={to}><span className="ov-face"><ShellIcon name={icon} />{label}
            <svg className="ov-arrow" viewBox="0 0 12 12" aria-hidden="true"><path d="M2 5h5V3h2v2h2v2H9v2H7V7H2z" /></svg></span></Link>)}
      </nav>
    </div>
  </section>;
}
