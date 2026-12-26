import type { ReactNode } from 'react';

import { deliverySummaries } from './delivery-summary';
import { roundBackground, type BackgroundTrace, type LiveRound } from './live-round-data';
import type { ReplyMonologue, TimelineRecord } from './timeline-data';
import { callStatus, durationText, MediaAttempts, objectEntries, plannerAction } from './timeline-item';
import './console-pages.css';
import './round-flow.css';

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
    <MediaAttempts value={call.media_attempts} modelName={callModelName} />
  </div>;
}

function BackgroundImages({ trace }: { trace: BackgroundTrace | undefined }) {
  if (!trace || (!trace.image_count && trace.reason_code !== 'capacity')) return null;
  const statuses: Record<string, string> = { running: '进行中', completed: '已完成', failed: '失败', cancelled: '已取消' };
  const counts = [
    typeof trace.inference_count === 'number' && `实际推理 ${trace.inference_count} 次`,
    typeof trace.joined_count === 'number' && `共享任务 ${trace.joined_count} 张`,
    typeof trace.cache_hit_count === 'number' && `缓存命中 ${trace.cache_hit_count} 张`,
  ].filter(Boolean);
  return <section className="console-flow-background"><h3>{counts.length ? '后台图片描述' : '后台图片描述（并行）'}
    {trace.round_id !== undefined && ` · 轮次 #${trace.round_id}`}</h3>
    <p>{trace.image_count} 张 · {statuses[trace.status] ?? '状态未知'}
      {typeof trace.duration_ms === 'number' && ` · ${durationText(trace.duration_ms)}`}</p>
    {counts.length > 0 && <p>{counts.join(' · ')}</p>}
    {trace.reason ? <p>{trace.reason}</p> : trace.reason_code === 'capacity' && <p>识图队列已满。</p>}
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
  const stages = liveDetail ? liveDetail.stage_timings : measured?.stage_timings;
  const wait = stages && typeof stages === 'object' && 'media_wait_ms' in stages ? stages.media_wait_ms : undefined;
  const backgroundTrace = roundBackground(round.events, live?.id === round.id ? live : null,
    round.messages.find(message => message.id === round.id));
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
    {typeof wait === 'number' && <p className="console-page-muted">其中识图等待 {wait} 毫秒</p>}
    <BackgroundImages trace={backgroundTrace} />
    {live?.background_only && live.id !== round.id && <BackgroundImages trace={background} />}
  </>;
}
