import { Button, Inline, ScrollEdge } from '../ui'
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from '@tanstack/react-router';
import { ThemeToggle } from '../Shell';
import { ShellIcon } from '../shell-icons';
import { RecoveryNotice } from './recovery-notice';
import { deliverySummaries } from './delivery-summary';
import { OverviewBoard } from './overview-layout';
import { OverviewTile, StatusEmitter, useOverviewTilt } from './overview-motion';
import { apiData } from '../lib/api';
import { typedGet } from '../lib/typed-api';
import { queryKeys } from '../lib/query';
import { runActiveRequest, useInitialReadWait } from '../lib/wait';
import { accessRevoked, displayError, eventName, formatRecordTime, readTimeline } from './timeline-data';
import type { ReplyMonologue, TimelineRecord } from './timeline-data';
import { callStatus, durationText, objectEntries, plannerAction } from './timeline-item';
import { SubagentStatusPanel } from './subagent-status-panel';
import { PlannerUiPanel } from './planner-ui-panel';
import { ImpulsePanel } from './impulse-panel';
import './console-pages.css';
import './overview.css';

interface LiveRound {
  id: number;
  calls: Record<string, unknown>[];
  tools: Record<string, unknown>[];
  suggestion?: SuggestionSnapshot | null;
  total_first_token_ms: number | null;
  total_end_to_end_ms?: number | null;
  background_only?: boolean;
  background_images?: BackgroundTrace;
}

interface BackgroundTrace { status: string; image_count: number; duration_ms?: number; reason?: string }

interface SuggestionSnapshot {
  should_reply: boolean;
  monologue: string;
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
  '收到消息', '判断', '规划', '内心独白', '向量召回', '重排序', '表达选择', '生成回复', '其它', '投递',
] as const;

/** Duration of the most recent finished round, shown above the current round. */
function latestCompletedTiming(records: TimelineRecord[], live: LiveRound | null) {
  const pick = (total: unknown, endToEnd: unknown) => typeof total === 'number'
    ? { total, endToEnd: typeof endToEnd === 'number' ? endToEnd : undefined } : null;
  if (live && !live.background_only) {
    const current = pick(live.total_first_token_ms, live.total_end_to_end_ms);
    if (current) return current;
  }
  for (const record of [...records].reverse()) {
    const found = pick(record.metadata.total_first_token_ms, record.metadata.total_end_to_end_ms);
    if (found) return found;
  }
  return null;
}

function callStage(call: Record<string, unknown>, tool: boolean): number {
  if (tool) return 2;
  const organ = String(call.organ ?? '');
  const label = String(call.label ?? '').toLowerCase();
  if (organ === 'judge') return 1;
  if (organ === 'planner') return 2;
  if (organ.toLowerCase().includes('embedding') || label.includes('embedding') || label.includes('向量')) return 4;
  if (organ.toLowerCase().includes('rerank') || label.includes('rerank') || label.includes('重排')) return 5;
  if (label === '表达选择' || (organ === 'fast_model' && call.task === 'expression_selection')) return 6;
  if (organ === 'replyer' || label === '分段' || (organ === 'fast_model' && call.task === 'reply_segments')) return 7;
  return 8;
}

function callDuration(milliseconds: number): string {
  return milliseconds < 50 ? '<0.1 秒' : `${(milliseconds / 1000).toFixed(1)} 秒`;
}

/** Strip provider prefixes such as `[provider]` and `vendor/` so call details show only the model name. */
export function callModelName(raw: unknown): string {
  if (typeof raw !== 'string') return '';
  const trimmed = raw.trim();
  if (!trimmed) return '';
  const withoutBracket = trimmed.replace(/^\[[^\]]+\]\s*/, '').trim();
  const slash = withoutBracket.lastIndexOf('/');
  const stripped = slash >= 0 ? withoutBracket.slice(slash + 1).trim() : withoutBracket;
  return stripped || withoutBracket || trimmed;
}

function CallRow({ call, tool = false }: { call: Record<string, unknown>; tool?: boolean }) {
  const title = tool ? plannerAction(String(call.action)) : callModelName(call.model);
  const status = String(call.status ?? '');
  const running = status === 'running';
  const waiting = status === 'requested';
  const terminalStatus = ['failed', 'rejected', 'not_run', 'cancelled'].includes(status);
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
    {title && <p className="console-flow-call-title">{title}</p>}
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

const settledActionStatuses = new Set(['completed', 'failed', 'rejected', 'not_run', 'cancelled', 'succeeded', 'success']);

/** Drop a bare `requested` action when the immediately following entry settles the same action. */
export function visiblePlanActions(actions: Record<string, unknown>[]): Record<string, unknown>[] {
  return actions.filter((action, index) => {
    if (String(action.status ?? '') !== 'requested') return true;
    const reason = typeof action.reason === 'string' ? action.reason.trim() : '';
    if (reason) return true;
    const next = actions[index + 1];
    if (!next) return true;
    return String(next.action ?? '') !== String(action.action ?? '')
      || !settledActionStatuses.has(String(next.status ?? ''));
  });
}

export function RoundFlow({ records, live, idle, replyMonologues }: {
  records: TimelineRecord[]; live: LiveRound | null; idle?: ReactNode; replyMonologues?: ReplyMonologue[];
}) {
  const round = latestRound(records, live);
  const background = live?.background_images;
  const lastTiming = latestCompletedTiming(records, live);
  const lastTotal = lastTiming && <p className="console-flow-last-total">上一轮用时 · {durationText(lastTiming.total)}
    {typeof lastTiming.endToEnd === 'number' && ` · 端到端 ${durationText(lastTiming.endToEnd)}`}</p>;
  if (!round) return <>
    {lastTotal}
    {idle ?? <p className="console-page-muted">待机中</p>}
    <BackgroundImages trace={background} />
  </>;
  const judgments = round.events.filter(record => record.event_type === 'judgment');
  const plans = round.events.filter(record => ['reply_reference', 'reply_declined', 'planning_interrupted'].includes(record.event_type));
  const suggestions = plans.filter(record => record.event_type === 'reply_reference');
  const planningOutcomes = plans.filter(record => record.event_type !== 'reply_reference');
  const finalPlan = suggestions.at(-1);
  const deliveries = round.events.filter(record => ['reply_delivered', 'reply_delivery_failed'].includes(record.event_type));
  const liveDetail = live?.id === round.id && !live.background_only ? live : null;
  const summaries = deliverySummaries(deliveries);
  const awaiting = summaries.some(item => item.status === 'running');
  const incomplete = summaries.some(item => item.status === 'unknown');
  const terminal = summaries.length ? !awaiting && !incomplete : planningOutcomes.length > 0
    || suggestions.some(record => record.content.startsWith('建议不回复'));
  const measured = [...round.events].reverse().find(record => record.metadata.organ_calls
    || record.metadata.planner_tools || record.metadata.total_first_token_ms !== undefined)?.metadata;
  const calls = liveDetail?.calls ?? objectEntries(measured?.organ_calls);
  const tools = liveDetail?.tools ?? objectEntries(measured?.planner_tools);
  const messageRows = round.messages.length > 2 ? [round.messages[0], round.messages[round.messages.length - 1]] : round.messages;
  const separateJudge = calls.some(call => call.organ === 'judge');
  const judgmentsContent = judgments.map(record => <p key={record.id}>{record.content}</p>);
  const planningContent = [
    ...(!separateJudge ? judgmentsContent : []),
    ...planningOutcomes.map(record => <p key={record.id}>{record.content}</p>),
    ...plans.flatMap(record => visiblePlanActions(objectEntries(record.metadata.actions)).map((action, index) => {
      const status = String(action.status);
      const state = ['failed', 'rejected', 'not_run', 'cancelled'].includes(status) ? ` · ${callStatus(status)}` : '';
      return <p key={`${record.id}-${index}`}>{plannerAction(String(action.action))}{state}
        {typeof action.reason === 'string' && action.reason && `：${action.reason}`}</p>;
    })),
  ];
  const eventContents = [
    messageRows.map(record => {
      const sender = String(record.metadata.sender_name || record.actor_id || '').trim() || '系统';
      return <p className="console-flow-message" key={record.id}>
        {sender}：{Array.from(record.content).slice(0, 160).join('')}
        {Array.from(record.content).length > 160 && '…'}</p>;
    }),
    separateJudge ? judgmentsContent : [],
    planningContent,
    [], [], [], [], [], [],
    summaries.map(item => <p key={item.id}>{item.text}</p>),
  ];
  const historicalMonologue = replyMonologues?.find(item => item.plan_id === finalPlan?.id);
  const liveSuggestion = liveDetail?.suggestion;
  const monologue = liveSuggestion?.should_reply ? liveSuggestion.monologue : historicalMonologue?.content;
  const contents = [eventContents[0], eventContents[1], eventContents[2], monologue ? [<p key="monologue">{monologue}</p>] : [],
    eventContents[4], eventContents[5], eventContents[6], eventContents[7], eventContents[8], eventContents[9]];
  const lastContent = contents.reduce((latest, content, index) => content.length ? index : latest, -1);
  const callStages = calls.map(call => callStage(call, false));
  const toolStages = tools.map(() => 2);
  const lastStarted = Math.max(lastContent, ...callStages, ...toolStages, -1);
  const runningCalls = calls.filter(call => ['running', 'requested'].includes(String(call.status)));
  const ongoing = Math.max(-1, ...runningCalls.map(call => callStage(call, false)),
    tools.some(tool => ['running', 'requested'].includes(String(tool.status))) ? 2 : -1);
  const nextStage = lastStarted === 0 && !separateJudge ? 2 : lastStarted >= 7 ? flowStages.length - 1 : lastStarted + 1;
  const active = awaiting ? flowStages.length - 1 : terminal || incomplete ? -1 : ongoing >= 0 ? ongoing : liveDetail ? nextStage : -1;
  const total = liveDetail?.total_first_token_ms ?? measured?.total_first_token_ms;
  const endToEnd = liveDetail?.total_end_to_end_ms ?? measured?.total_end_to_end_ms;
  const completedBackground = [...round.events].reverse().find(record => record.event_type === 'background_images')?.metadata.background_images;
  const backgroundTrace = completedBackground && typeof completedBackground === 'object'
    ? completedBackground as BackgroundTrace : background;
  const deliveryState = awaiting ? 'running' : incomplete ? 'unknown'
    : summaries.some(item => item.status === 'partial') ? 'partial'
    : summaries.some(item => item.status === 'failed') ? 'failed'
    : summaries.some(item => item.status === 'cancelled') ? 'cancelled' : 'done';
  return <>
    {lastTotal}
    <p className="console-page-muted">{round.id ? `轮次 #${round.id}` : '当前来信'}</p>
    {round.messages.length > 2 && <p className="console-page-muted">本轮共 {round.messages.length} 条来信</p>}
    <ol className="console-overview-flow">
      {flowStages.map((label, index) => {
        const stageCalls = calls.filter(call => callStage(call, false) === index);
        const stageTools = index === 2 ? tools : [];
        const present = contents[index].length > 0 || stageCalls.length > 0 || stageTools.length > 0;
        if (!present && active !== index) return null;
        return <li key={label} data-state={index === flowStages.length - 1 && summaries.length ? deliveryState : active === index ? 'running' : present ? 'done' : 'skipped'}>
          <strong>{label}</strong><div>{contents[index]}
            {label === '投递' && deliveries.some(record => record.event_type === 'reply_delivery_failed') &&
              <details><summary>查看失败或取消原因</summary>
                {deliveries.filter(record => record.event_type === 'reply_delivery_failed').map(record =>
                  <p key={record.id}>{record.content}</p>)}
              </details>}
            {stageCalls.map((call, position) => <CallRow call={call} key={position} />)}
            {stageTools.map((call, position) => <CallRow call={call} tool key={position} />)}
            {!present && active === index && <p className="console-flow-stage-waiting">{index === flowStages.length - 1 ? '等待投递回执' : '进行中'}<span className="console-flow-cursor" aria-hidden="true">▋</span></p>}
          </div>
        </li>;
      })}
    </ol>
    {terminal && !calls.length && !tools.length && <p className="console-page-muted">没有调用记录</p>}
    <p className="console-flow-total">本轮总用时 · {awaiting ? '进行中' : incomplete ? '回执不全' : typeof total === 'number' ? durationText(total)
      : !terminal && (liveDetail || !round.events.length) ? '进行中' : '—'}
      {typeof endToEnd === 'number' && ` · 端到端 ${durationText(endToEnd)}`}</p>
    <BackgroundImages trace={backgroundTrace} />
  </>;
}

export default function Overview() {
  const page = useRef<HTMLElement>(null);
  useOverviewTilt(page);
  const client = useQueryClient();
  const [liveFailures, setLiveFailures] = useState(0);
  const snapshot = useQuery({ queryKey: snapshotKey, queryFn: ({ signal }) => typedGet('/api/overview', { signal }),
    refetchInterval: overviewSampleMs });
  const recent = useQuery({ queryKey: recentKey,
    queryFn: ({ signal }) => readTimeline(24, recentLimit, signal, '', undefined, true),
    refetchInterval: overviewSampleMs });
  const visible = accessRevoked(snapshot.error) ? undefined : snapshot.data;
  const timeline = accessRevoked(recent.error) ? undefined : recent.data;
  useInitialReadWait(snapshot.isFetching, visible !== undefined);
  useInitialReadWait(recent.isFetching, timeline !== undefined);
  const traceActive = Boolean(visible && !visible.maintenance_paused && (visible.thinking || visible.background_images_running));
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
  const records = timeline?.records;
  const signal = visible?.maintenance_paused ? 'paused' : visible?.thinking === true ? 'thinking' : visible?.thinking === false ? 'idle' : 'unknown';
  const state = { paused: '维护暂停中', thinking: '正在想', idle: '空闲', unknown: '状态未知' }[signal];
  const stateLines = visible?.state_text.split('\n').map(line => line.trim()).filter(Boolean) ?? [];
  const percent = visible?.energy_level === null ? null : visible?.energy_level === undefined ? undefined : Math.round(visible.energy_level * 100);
  const refreshSnapshot = () => void runActiveRequest(() => snapshot.refetch());
  const refreshRecent = () => void runActiveRequest(() => recent.refetch());
  return <section ref={page} className="console-overview-page" aria-labelledby="console-overview-title">
    <header className="ov-head ui-header-stitch"><div><h1 id="console-overview-title">总览</h1>
      <Inline className="ov-meta">
        {visible && <time>{new Date().toLocaleDateString('zh-CN', { year: 'numeric', month: 'long', day: 'numeric', weekday: 'long' })}</time>}
        {visible?.version && <details className="ov-about ui-disclosure-popup"><summary>关于</summary><span>AUREUS V{visible.version}</span></details>}
      </Inline></div>
      <Inline className="ov-controls" wrap={false}><ThemeToggle /></Inline>
    </header>
    <RecoveryNotice />
    {visible?.restart_required && <p className="console-page-banner">仍有已保存的配置等待重启后生效。</p>}
    <OverviewBoard>
      <OverviewTile><Inline justify="between" wrap={false}>
        <div className="ov-status-body"><StatusEmitter state={signal} /><div><h2 className="ov-label">运行状态</h2>
          <div className="ov-readout" role="status" aria-atomic="true">{snapshot.isPending ? '读取中…' : state}</div></div></div>
        {!snapshot.error && <span className="ov-period"><Button variant="ghost" iconOnly data-motion-press="none" className="ov-refresh"
          aria-label="刷新运行状态" title="刷新运行状态" onClick={refreshSnapshot} disabled={snapshot.isFetching}><ShellIcon name="refresh" /></Button></span>}
      </Inline>
        {visible && <div className="ov-task"><span>当前任务</span><strong>{visible.maintenance_paused ? '—' : visible.current_task || '待机'}</strong></div>}
        {snapshot.error && <div className="console-page-error" role="alert">
          <p>{displayError(snapshot.error)}</p><Button onClick={refreshSnapshot} disabled={snapshot.isFetching}>重试运行状态</Button>
        </div>}
      </OverviewTile>
      {visible && <>
        <OverviewTile className="ov-energy"><h2 className="ov-label"><ShellIcon name="zap" />精力</h2>
          <Inline className="ov-energy-line" align="baseline"><strong className="ov-readout">{percent == null ? '不限' : `${percent}%`}</strong>
            {visible.energy_tier && percent != null && <span className="ov-period">{visible.energy_tier}档</span>}</Inline>
          <div className={percent == null ? 'ov-gauge unlimited' : 'ov-gauge'} role={percent == null ? undefined : 'meter'}
            aria-hidden={percent == null || undefined} aria-label="精力" aria-valuenow={percent ?? undefined} aria-valuemin={0} aria-valuemax={100}>
            <div className="ov-cells"><i style={{ width: `${percent ?? 0}%` }} /></div></div>
        </OverviewTile>
        <OverviewTile><Inline className="ov-card-head" justify="between" wrap={false}><h2 className="ov-label"><ShellIcon name="pulse" />状态摘要</h2></Inline>
          <div className="ov-state">{stateLines.slice(0, 3).map((line, index) => <p key={index}>{line}</p>)}
          {!stateLines.length && <p className="ov-empty">暂无状态记录</p>}
          {stateLines.length > 3 && <details><summary>更多状态（{stateLines.length - 3}）</summary>
            {stateLines.slice(3).map((line, index) => <p key={index}>{line}</p>)}</details>}</div>
        </OverviewTile>
      </>}
      <OverviewTile><Inline className="ov-card-head" justify="between" wrap={false}><h2 className="ov-label"><ShellIcon name="callDetail" />调用详情</h2>
        <span className="ov-period">最新一轮</span></Inline>
      <ScrollEdge><div className="ov-call-body">
        {recent.isPending && <p role="status">正在读取活动…</p>}
        {recent.error && !records && <p className="console-page-muted">近期记录读取失败，可在最近动态中重试。</p>}
        {traceActive && live.error && (accessRevoked(live.error) || liveFailures >= liveRoundFailureThreshold)
          && <p role="alert">调用详情暂时无法更新：{displayError(live.error)}</p>}
        {records && <RoundFlow records={records} replyMonologues={timeline.reply_monologues}
          live={traceActive && !accessRevoked(live.error) && live.data?.active ? live.data.round : null} />}
      </div></ScrollEdge></OverviewTile>
      <PlannerUiPanel state={visible?.planner_ui_state} />
      {visible && <ImpulsePanel open_loops={visible.open_loops} last_impulse={visible.last_impulse} />}
      <OverviewTile><Inline className="ov-card-head" justify="between" wrap={false}><h2 className="ov-label"><ShellIcon name="timeline" />最近动态</h2><span className="ov-period">近 24 小时
        {!recent.error && <Button variant="ghost" iconOnly data-motion-press="none" className="ov-refresh"
          aria-label="刷新最近动态" title="刷新最近动态" onClick={refreshRecent} disabled={recent.isFetching}><ShellIcon name="refresh" /></Button>}</span></Inline>
        {recent.isPending && <p role="status">正在读取动态…</p>}
        {recent.error && <div className="console-page-error" role="alert">
          <p>{displayError(recent.error)}</p><Button onClick={refreshRecent} disabled={recent.isFetching}>重试最近动态</Button>
        </div>}
        {records && (records.length ? <ul className="ov-activity">{records.slice(-3).reverse().map(record => <li key={record.id}>
          <span>{eventName(record)}</span><time dateTime={record.time}>{formatRecordTime(record.time)}</time>
        </li>)}</ul> : <p className="ov-empty">近 24 小时没有动态</p>)}
      </OverviewTile>
      <SubagentStatusPanel subagents={visible?.subagents} />
    </OverviewBoard>
    <nav className="ov-links" aria-label="常用页面">
      {([['/chat', 'chat', '私聊'], ['/monitor', 'pulse', '内部状态'], ['/timeline', 'timeline', '时间线'], ['/persona', 'persona', '人设']] as const)
        .map(([to, icon, label]) => <Link key={to} className="ov-slot ov-link" to={to}><span className="ov-face"><ShellIcon name={icon} />{label}
          <ShellIcon name="arrowRight" /></span></Link>)}
    </nav>
  </section>;
}
