import { Button, Inline, ScrollEdge } from '../ui'
import { useEffect, useRef, useState } from 'react';
import { CancelledError, hashKey, type QueryClient, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from '@tanstack/react-router';
import { ThemeToggle } from '../Shell';
import { ShellIcon } from '../shell-icons';
import { RecoveryNotice } from './recovery-notice';
import { RoundFlow } from './round-flow';
import { readLiveRound } from './live-round-data';
import { OverviewBoard } from './overview-layout';
import { OverviewTile, StatusEmitter, useOverviewTilt } from './overview-motion';
import { typedGet } from '../lib/typed-api';
import { queryKeys } from '../lib/query';
import { runActiveRequest, useInitialReadWait } from '../lib/wait';
import { accessRevoked, displayError, eventName, formatRecordTime, readTimeline } from './timeline-data';
import { SubagentStatusPanel } from './subagent-status-panel';
import { PlannerUiPanel } from './planner-ui-panel';
import { ImpulsePanel } from './impulse-panel';
import './console-pages.css';
import './overview.css';

const snapshotKey = [...queryKeys.overview, 'snapshot'] as const;
const recentKey = [...queryKeys.timeline, 'overview-recent'] as const;
const roundKey = [...queryKeys.overview, 'live-round'] as const;
const overviewSampleMs = 10_000;
const liveRoundSampleMs = 1000;
const recentLimit = 60;
const liveRoundTimeoutMs = 5000;
const liveRoundFailureThreshold = 3;

export function watchOverviewRound(client: QueryClient, warn: (message: string | null) => void) {
  const roundHash = hashKey(roundKey);
  let failures = 0;
  // A cold retry clears the observer's error before it settles. Count only completed reads.
  return client.getQueryCache().subscribe(event => {
    if (event.type !== 'updated' || event.query.queryHash !== roundHash) return;
    const { action } = event;
    if (action.type === 'success' && !action.manual) {
      failures = 0;
      warn(null);
    } else if (action.type === 'error' && !(action.error instanceof CancelledError)) {
      failures += 1;
      if (accessRevoked(action.error) || failures >= liveRoundFailureThreshold) {
        warn(displayError(action.error));
      }
    }
  });
}

export async function readOverviewRound(signal: AbortSignal) {
  const controller = new AbortController();
  const stop = () => controller.abort(signal.reason);
  signal.addEventListener('abort', stop, { once: true });
  if (signal.aborted) stop();
  const timeout = setTimeout(() => controller.abort(new Error('实时读取超时。')), liveRoundTimeoutMs);
  try {
    return await readLiveRound(controller.signal);
  } finally {
    clearTimeout(timeout);
    signal.removeEventListener('abort', stop);
  }
}

export default function Overview() {
  const page = useRef<HTMLElement>(null);
  useOverviewTilt(page);
  const client = useQueryClient();
  const [liveWarning, setLiveWarning] = useState<string | null>(null);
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
    queryFn: ({ signal }) => readOverviewRound(signal), enabled: traceActive, staleTime: 0,
    refetchInterval: query => traceActive && !accessRevoked(query.state.error) && query.state.data?.active !== false
      ? liveRoundSampleMs : false });
  useEffect(() => {
    if (traceActive) return watchOverviewRound(client, setLiveWarning);
    setLiveWarning(null);
    void client.resetQueries({ queryKey: roundKey, exact: true });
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
        {traceActive && liveWarning !== null
          && <p role="alert">调用详情暂时无法更新：{liveWarning}</p>}
        {records && <RoundFlow records={records} replyMonologues={timeline.reply_monologues}
          live={traceActive && !accessRevoked(live.error) && live.data?.active ? live.data.round : null} />}
      </div></ScrollEdge></OverviewTile>
      <PlannerUiPanel state={visible?.planner_ui_state} />
      {visible && <ImpulsePanel thoughts={visible.thoughts} last_impulse={visible.last_impulse} />}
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
