import { LoadingDots, ActivityList, DashboardPage, Disclosure, Facts, FieldHelp, Grid, Meter, RegionFeedback, Stack, Text, Timestamp } from '../ui'
import { BoundedFeed, DashboardActions, DashboardCard, StatusReadout, TileLinks } from '../ui/Dashboard'
import { PackedBoard } from '../ui/PackedBoard'
import { StatusEmitter } from '../ui/StatusEmitter'
import { useEffect, useState } from 'react'
import { type QueryClient, useQuery, useQueryClient } from '@tanstack/react-query';
import { ThemeToggle } from '../Shell';
import { RecoveryNotice } from './recovery-notice';
import { RoundFlow } from './round-flow';
import { liveRoundFailureThreshold, readLiveRound, watchReadFailures } from './live-round-data';
import { overviewSnapshot, queryKeys } from '../lib/query';
import { useReadAction } from '../lib/wait';
import { accessRevoked, displayError, eventName, formatRecordTime, readTimeline } from './timeline-data';
import { SubagentStatusPanel } from './subagent-status-panel';
import { PlannerUiPanel } from './planner-ui-panel';
import { ImpulsePanel } from './impulse-panel';
import { statusLines } from './status-summary';

const recentKey = [...queryKeys.timeline, 'overview-recent'] as const;
const roundKey = [...queryKeys.overview, 'live-round'] as const;
const overviewSampleMs = 10_000;
const liveRoundSampleMs = 1000;
const recentLimit = 60;
const liveRoundTimeoutMs = 5000;

export function watchOverviewRound(client: QueryClient, warn: (message: string | null) => void) {
  return watchReadFailures(client, roundKey, (error, failures) => {
    if (!error) warn(null);
    else if (accessRevoked(error) || failures >= liveRoundFailureThreshold) warn(displayError(error));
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
  const client = useQueryClient();
  const [liveWarning, setLiveWarning] = useState<string | null>(null);
  const snapshot = useQuery({ ...overviewSnapshot, refetchInterval: overviewSampleMs });
  const recent = useQuery({ queryKey: recentKey, meta: { clearOnNotFound: true },
    queryFn: ({ signal }) => readTimeline(24, recentLimit, signal, '', undefined, true),
    refetchInterval: overviewSampleMs });
  const visible = accessRevoked(snapshot.error) ? undefined : snapshot.data;
  const timeline = accessRevoked(recent.error) ? undefined : recent.data;
  const traceActive = Boolean(visible && !visible.maintenance_paused && (visible.thinking || visible.background_images_running));
  const live = useQuery({ queryKey: roundKey, meta: { clearOnNotFound: true },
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
  const task = visible && !visible.maintenance_paused ? visible.current_task?.trim() : '';
  const showTask = Boolean(task && task !== '待机');
  const stateLines = visible ? statusLines(visible) : [];
  const summary = stateLines.slice(0, 3).filter(Boolean);
  const details = stateLines.slice(3).filter(Boolean);
  const percent = visible?.energy_level === null ? null : visible?.energy_level === undefined ? undefined : Math.round(visible.energy_level * 100);
  const warning = traceActive ? liveWarning : null;
  const retrySnapshot = useReadAction('运行状态', true, snapshot.refetch);
  const refreshRecent = useReadAction('最近动态', !!recent.error, recent.refetch);
  const retryLive = useReadAction('调用详情', true, live.refetch);
  const liveRound = traceActive && !accessRevoked(live.error) && live.data?.active ? live.data.round : null;
  const awaitingLive = traceActive && !live.data && !records?.length;
  const waitingForRound = !liveRound && (recent.isPending || (awaitingLive && records && !warning));
  const restart = visible?.restart_required ? '配置待重启' : undefined;
  const updated = visible && new Date(snapshot.dataUpdatedAt)
  return <DashboardPage title="总览" headingId="console-overview-title"
    actions={<DashboardActions
      date={updated && <Timestamp value={updated.toISOString()}
        label={updated.toLocaleDateString('zh-CN', { year: 'numeric', month: 'long', day: 'numeric', weekday: 'long' })} />}
      info={visible?.version && <FieldHelp title="关于">AUREUS V{visible.version}</FieldHelp>}>
      <ThemeToggle />
    </DashboardActions>}
    panel={<>
      <PackedBoard>
        <RecoveryNotice />
        <DashboardCard title="运行状态" leading={<StatusEmitter state={signal} />}
          footer={<Grid minItemWidth="9em" gap="sm">
            {showTask && <Facts items={[{ label: '当前任务', value: task }]} />}
            <RegionFeedback compact operation="运行状态"
              phase={snapshot.error ? visible ? 'stale' : 'error' : 'idle'}
              message={snapshot.error ? visible ? '未更新' : '读取失败' : restart}
              detail={snapshot.error ? [displayError(snapshot.error), restart].filter(Boolean).join('\n') : undefined}
              action={snapshot.error || retrySnapshot.pending ? retrySnapshot : undefined} />
          </Grid>}>
          <StatusReadout value={snapshot.isPending ? <LoadingDots label="读取中…" inline /> : state} />
        </DashboardCard>
        <DashboardCard title="精力" icon="zap">
          <StatusReadout value={snapshot.isPending ? <LoadingDots label="正在读取精力…" inline /> : !visible ? '—' : percent == null ? '不限' : `${percent}%`}
            detail={visible?.energy_tier && percent != null ? visible.energy_tier + '档' : undefined} />
          <Meter label="精力" percent={percent} variant="battery" />
        </DashboardCard>
        {(snapshot.isPending || summary.length > 0 || details.length > 0) && <DashboardCard title="状态摘要" icon="pulse">
          <Stack gap="xs">
            {snapshot.isPending && <Text><LoadingDots label="正在读取状态摘要…" /></Text>}
            {summary.map((line, index) => <Text key={index}>{line}</Text>)}
            {details.length > 0 && <Disclosure summary={`更多状态（${details.length}）`}>
              {details.map((line, index) => <Text key={index}>{line}</Text>)}
            </Disclosure>}
          </Stack>
        </DashboardCard>}
        <DashboardCard title="调用详情" icon="callDetail" actions={
          <RegionFeedback compact operation="实时调用" phase={warning ? liveRound ? 'stale' : 'error' : 'idle'}
            message={warning ? '实时未更新' : undefined} detail={warning ?? undefined}
            action={warning || (traceActive && retryLive.pending) ? retryLive : undefined} />}>
          <BoundedFeed compact label="调用阶段">
            {waitingForRound && <Text><LoadingDots label={recent.isPending ? '正在读取活动…' : '正在读取调用…'} /></Text>}
            {recent.error && !records && !liveRound && <Text>近期记录读取失败，可在最近动态中重试。</Text>}
            {!awaitingLive && (records || liveRound) && <RoundFlow compact records={records ?? []}
              replyMonologues={timeline?.reply_monologues} live={liveRound} />}
          </BoundedFeed>
        </DashboardCard>
        <PlannerUiPanel state={visible?.planner_ui_state} />
        {visible && <ImpulsePanel thoughts={visible.thoughts} last_impulse={visible.last_impulse} />}
        <DashboardCard title="最近动态" icon="timeline" actions={
          <RegionFeedback compact plainRefresh operation="最近动态" phase={recent.error ? records ? 'stale' : 'error' : 'idle'}
            message={recent.error ? records ? '未更新' : '读取失败' : '近 24 小时'}
            detail={recent.error ? displayError(recent.error) : undefined} action={refreshRecent} />}>
          {recent.isPending && <Text><LoadingDots label="正在读取动态…" /></Text>}
          {records && (records.length ? <ActivityList label="最近动态" items={records.slice(-3).reverse().map(record => ({
            id: record.id, title: eventName(record), dateTime: record.time, time: formatRecordTime(record.time),
          }))} /> : !recent.error && <Text>暂无动态</Text>)}
        </DashboardCard>
        <SubagentStatusPanel subagents={visible?.subagents} />
      </PackedBoard>
      <TileLinks label="常用页面" items={[
        { to: '/chat', icon: 'chat', label: '私聊' }, { to: '/monitor', icon: 'pulse', label: '内部状态' },
        { to: '/timeline', icon: 'timeline', label: '时间线' }, { to: '/persona', icon: 'persona', label: '人设' },
      ]} />
    </>} />
}
