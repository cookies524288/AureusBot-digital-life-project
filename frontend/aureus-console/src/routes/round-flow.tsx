import { Fragment, type ReactNode } from 'react';

import { Facts, Outcome, Stack, StageRow, Text } from '../ui';
import { BackgroundImages } from './background-images';
import type { LiveRound } from './live-round-data';
import { ImageRecall } from './monitor/image-recall';
import {
  attemptTone, callModelName, describeRound, latestCompletedTiming, latestRound, stageAttempts, stages, subtask, type Stage,
} from './round-data';
import { hasRoundStages, measured, RoundStages, RoundTiming } from './round-timing';
import type { ReplyMonologue, TimelineRecord } from './timeline-data';
import { callStatus, MediaAttempts, plannerAction } from './timeline-item';

type Detail = ReturnType<typeof describeRound>;
type Attempt = Detail['calls'][number];

function briefDuration(milliseconds: unknown) {
  if (!measured(milliseconds)) return;
  if (milliseconds === 0) return '0 毫秒';
  return milliseconds < 50 ? '<0.1 秒' : `${(milliseconds / 1000).toFixed(1)} 秒`;
}

function reasonOf(attempt?: Attempt) {
  return typeof attempt?.reason === 'string' ? attempt.reason : undefined;
}

function attemptStatus(attempt: Attempt, compact = false) {
  if (compact && measured(attempt.duration_ms) && attemptTone(attempt) === 'success') return;
  return callStatus(String(attempt.status ?? '状态未知'));
}

function Incoming({ messages, preview }: { messages: TimelineRecord[]; preview: boolean }) {
  if (!messages.length) return null;
  const single = preview && messages.length === 1;
  return <StageRow label="收到消息" status={messages.length > 1 ? messages.length + ' 条' : undefined}
    reason={single ? messages[0].content : undefined}>
    <Facts items={messages.map(record => {
      const sender = String(record.metadata.sender_name || record.actor_id || '').trim() || '系统';
      return single ? { label: '发送者', value: sender } : { label: sender, value: <Text preserve>{record.content}</Text> };
    })} />
  </StageRow>;
}

function Planning({ detail }: { detail: Detail }) {
  return <>
    {detail.missingCalls && !detail.deliveries.length && <Text>没有调用记录</Text>}
    {detail.decision && <Text preserve>{detail.decision}</Text>}
    {detail.reason && <Text preserve>{detail.reason}</Text>}
    {detail.actions.map((action, index) => <Facts key={index} items={[
      { label: '行动', value: plannerAction(String(action.action)) },
      { label: '状态', value: attemptStatus(action) },
      { label: '依据', value: reasonOf(action) },
    ]} />)}
  </>;
}

function planningFacts({ monologue, actions, tools }: Detail) {
  // A settled action can supersede its tool receipt when the reply source changes.
  const settled = new Set(actions.filter(action => ['success', 'error', 'cancelled'].includes(attemptTone(action)))
    .map(action => action.action));
  const evidence = [...actions, ...tools.filter(tool => !settled.has(tool.action))];
  const items = monologue?.trim() ? [{ label: '内心独白', value: monologue }] : [];
  for (const action of evidence) {
    if (attemptTone(action) === 'success' && typeof action.action === 'string' && action.action.trim()) {
      items.push({ label: '行动', value: plannerAction(action.action) });
    }
  }
  return items;
}

function CallStage({ stage, detail, compact }: { stage: Stage; detail: Detail; compact?: boolean }) {
  const calls = detail.grouped[stage] ?? [];
  const planning = stage === '规划';
  const judgments = stage === (detail.grouped['判断'] ? '判断' : '规划') ? detail.judgments : [];
  const hasPlan = planning && Boolean(detail.actions.length || detail.decision || detail.reason ||
    (detail.missingCalls && !detail.deliveries.length));
  const pending = planning && !calls.length && detail.status.title === '正在规划';
  const facts = compact && planning ? planningFacts(detail) : [];
  if (!calls.length && !judgments.length && !hasPlan && !pending && !facts.length) return null;
  const { primary: current, problem, previous } = stageAttempts(calls, hasPlan ? detail.actions : []);
  const multiple = calls.length > 1;
  const tone = current ? attemptTone(current) : pending ? 'running' : 'neutral';
  const duration = multiple ? undefined : calls[0]?.duration_ms;
  if (compact) {
    const names = [...new Set(calls.map(call => callModelName(call.model)).filter(Boolean))];
    return <StageRow label={names.length ? stage + ' ' + names.join('、') : stage}
      tone={tone} duration={duration === 0 ? '0 秒' : briefDuration(duration)}>
      {facts.length > 0 && <Facts items={facts} />}
    </StageRow>;
  }
  const status = current ? attemptStatus(current, !multiple && !problem) : pending ? '规划中' : undefined;
  const reason = problem ? reasonOf(problem) || attemptStatus(problem) : previous ? '此前' + attemptStatus(previous) : undefined;
  return <StageRow label={stage} duration={briefDuration(duration)}
    tone={tone} status={multiple && tone === 'success' ? previous ? '末次成功' : calls.length + ' 次' : status} reason={reason}>
    {(hasPlan || judgments.length > 0 || calls.length > 0) && <Stack gap="xs">
      {calls.map((call, index) => <Stack key={index} gap="xs">
        <Facts items={[
          { label: '任务', value: multiple ? subtask(call) : undefined },
          { label: '模型', value: callModelName(call.model) },
          { label: '状态', value: multiple ? attemptStatus(call) : undefined },
          { label: '耗时', value: measured(call.duration_ms) ? call.duration_ms + ' 毫秒' : undefined },
          { label: '依据', value: multiple || call !== problem ? reasonOf(call) : undefined },
        ]} />
        <MediaAttempts value={call.media_attempts} modelName={callModelName} />
      </Stack>)}
      {judgments.map(record => <Text preserve key={record.id}>{record.content}</Text>)}
      {hasPlan && <Planning detail={detail} />}
    </Stack>}
  </StageRow>;
}

function Tools({ tools }: { tools: Attempt[] }) {
  return tools.map((tool, index) => {
    const repeated = tools.some((other, i) => i !== index && other.action === tool.action);
    const reason = reasonOf(tool)?.trim();
    const exact = measured(tool.duration_ms) && tool.duration_ms > 0 ? tool.duration_ms + ' 毫秒' : undefined;
    return <StageRow key={String(tool.action) + ':' + index}
      label={plannerAction(String(tool.action))} status={attemptStatus(tool, !repeated)} tone={attemptTone(tool)}
      reason={reason} inlineReason duration={briefDuration(tool.duration_ms)} durationHelp={exact}>
      {reason && exact && <Facts items={[{ label: '耗时', value: exact }]} />}
    </StageRow>;
  });
}

function Receipt({ summary, missingCalls }: { summary: Detail['deliveries'][number]; missingCalls?: boolean }) {
  const { id, status, counts, records } = summary;
  const failure = records.find(record => record.event_type === 'reply_delivery_failed');
  const tone = status === 'done' ? 'success' : status === 'running' ? 'running' : status === 'cancelled' ? 'cancelled' : 'error';
  const delivered = counts && counts.confirmed + '/' + counts.expected;
  return <StageRow label="投递" status={status === 'done' ? delivered : summary.label}
    tone={tone} reason={failure?.content}>
    {missingCalls && <Text>没有调用记录</Text>}
    <Facts items={[
      { label: '回复', value: id === 'unknown' ? undefined : '#' + id },
      { label: '结果', value: status === 'done' ? summary.label : undefined },
      { label: '已送达', value: status !== 'done' ? delivered : undefined },
      { label: '失败', value: counts?.failed || undefined },
      { label: '取消', value: counts?.cancelled || undefined },
      { label: status === 'unknown' ? '缺少回执' : '待确认', value: counts?.pending || undefined },
    ]} />
    <Facts items={records.map(record => {
      const { segment, reconciled_after_restart: reconciled } = record.metadata;
      const label = reconciled ? '重启核对' : typeof segment === 'number' ? '第 ' + segment + ' 段' : '回执';
      return { label, value: record.event_type === 'reply_delivered' ? '已送达' : record.content };
    })} />
  </StageRow>;
}

function StageList({ detail }: { detail: Detail }) {
  return <>
    {stages.map(stage => <Fragment key={stage}>
      <CallStage stage={stage} detail={detail} />
      {stage === '规划' && <>
        <Tools tools={detail.tools} />
        {detail.monologue && <StageRow label="内心独白"><Text preserve>{detail.monologue}</Text></StageRow>}
      </>}
    </Fragment>)}
    {detail.deliveries.map((summary, index) => <Receipt key={summary.id} summary={summary}
      missingCalls={index === 0 && detail.missingCalls} />)}
    {hasRoundStages(detail.timings) && <StageRow label="阶段计时"><RoundStages value={detail.timings} /></StageRow>}
    <ImageRecall value={detail.imageRecall} />
    <BackgroundImages trace={detail.background} />
  </>;
}

export function RoundFlow({ records, live, idle, replyMonologues, compact }: {
  records: TimelineRecord[]; live: LiveRound | null; idle?: ReactNode; replyMonologues?: ReplyMonologue[];
  compact?: boolean;
}) {
  const round = latestRound(records, live);
  const detail = round && describeRound(round, live, replyMonologues);
  const measured = latestCompletedTiming(records, round?.id === live?.id ? live : null);
  const timingLabel = !measured?.id ? '最近用时' : compact || measured.id === round?.id ? undefined : '上一轮用时 #' + measured.id;
  return <Stack gap="xs" key={round?.id ?? round?.messages[0]?.id}>
    {detail && !detail.incomingOnly
      ? <Outcome title={detail.status.title} tone={detail.status.tone} context={'轮次 #' + round?.id} />
      : idle ?? <Text>待机中</Text>}
    {measured && <RoundTiming label={timingLabel} first={measured.first} end={measured.end} />}
    {compact && detail && stages.map(stage => <CallStage key={stage} stage={stage} detail={detail} compact />)}
    {!compact && round && detail && <>
      <Incoming messages={round.messages} preview={detail.incomingOnly && !idle} />
      <StageList detail={detail} />
    </>}
    {!compact && live?.background_only && live.id !== round?.id && <BackgroundImages trace={live.background_images} />}
  </Stack>;
}
