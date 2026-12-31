import { deliveryOutcome, deliverySummaries } from './delivery-summary';
import { roundBackground, type LiveRound } from './live-round-data';
import { measured } from './round-timing';
import type { ReplyMonologue, TimelineRecord } from './timeline-data';
import { objectEntries, plannerAction } from './timeline-item';

type Attempt = Record<string, unknown>;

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

function timing(first: unknown, end: unknown, id?: number) {
  if (!measured(first) && !measured(end)) return null;
  return { first, end, id };
}

/** Measurements describe a receipt, not the last segment or necessarily the visible round. */
export function latestCompletedTiming(records: TimelineRecord[], live: LiveRound | null) {
  let result = live && !live.background_only ? timing(live.total_first_token_ms, live.total_end_to_end_ms, live.id) : null;
  for (const record of [...records].reverse()) {
    if (record.event_type === 'background_images') continue;
    const found = timing(record.metadata.total_first_token_ms, record.metadata.total_end_to_end_ms, record.round_id);
    if (!found) continue;
    // A late segment from an older round cannot replace a newer measurement.
    if (!result || (found.id && result.id && found.id > result.id)) result = found;
  }
  return result;
}

export const stages = ['判断', '规划', '向量召回', '重排序', '表达选择', '生成回复', '其它'] as const;
export type Stage = typeof stages[number];

function callStage(call: Attempt): Stage {
  const organ = String(call.organ ?? '').toLowerCase();
  const label = String(call.label ?? '').toLowerCase();
  if (organ === 'judge') return '判断';
  if (organ === 'planner') return '规划';
  if (organ.includes('embedding') || label.includes('embedding') || label.includes('向量')) return '向量召回';
  if (organ.includes('rerank') || label.includes('rerank') || label.includes('重排')) return '重排序';
  if (label === '表达选择' || (organ === 'fast_model' && call.task === 'expression_selection')) return '表达选择';
  if (organ === 'replyer' || label === '分段' || (organ === 'fast_model' && call.task === 'reply_segments')) return '生成回复';
  return '其它';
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

export function attemptTone(attempt: Attempt) {
  switch (attempt.status) {
    case 'requested': case 'running': return 'running';
    case 'cancelled': return 'cancelled';
    case 'rejected': case 'failed': case 'not_run': return 'error';
    case 'completed': case 'succeeded': case 'success': return 'success';
    default: return 'neutral';
  }
}

export function subtask(call: Attempt) {
  if (call.organ === 'replyer') return '生成正文';
  if (call.organ === 'text_embedding') return '文本向量';
  if (call.organ === 'image_embedding') return '图片向量';
  if (call.label === '分段' || call.task === 'reply_segments') return '回复分段';
  return undefined;
}

/** A successful image embedding cannot settle a failed text embedding, even in the same stage. */
function latestByTask(calls: Attempt[]) {
  const last = new Map<string, Attempt>();
  for (const call of calls) {
    const task = call.task ?? (call.organ === 'fast_model' ? call.label : call.organ);
    last.set(JSON.stringify([call.organ, task ?? call.label]), call);
  }
  return [...last.values()];
}

export function stageAttempts(calls: Attempt[], actions: Attempt[]) {
  const current = latestByTask(calls);
  const failed = (attempt: Attempt) => attemptTone(attempt) === 'error';
  const cancelled = (attempt: Attempt) => attemptTone(attempt) === 'cancelled';
  const issue = current.find(failed) ?? current.find(cancelled);
  const active = calls.find(call => attemptTone(call) === 'running');
  const previous = calls.find(failed) ?? calls.find(cancelled);
  const action = actions.find(failed) ?? actions.find(cancelled);
  return {
    primary: active ?? issue ?? calls.at(-1) ?? action,
    problem: issue ?? action,
    previous: !issue ? previous : undefined,
  };
}

function progress(live: LiveRound | null, calls: Attempt[], tools: Attempt[], finalPlan?: TimelineRecord) {
  if (live?.suggestion?.should_reply === false) return { title: '决定不回复', tone: 'neutral' } as const;
  const running = calls.find(call => attemptTone(call) === 'running');
  if (running) {
    const stage = callStage(running);
    return { title: '正在' + (stage === '其它' ? '调用模型' : stage), tone: 'running' } as const;
  }
  const requested = tools.find(tool => attemptTone(tool) === 'running');
  if (requested) return { title: '正在' + plannerAction(String(requested.action)), tone: 'running' } as const;
  const last = latestByTask(calls).find(call => call.organ === 'replyer' && attemptTone(call) !== 'success') ?? calls.at(-1);
  if (last && attemptTone(last) === 'error') return { title: callStage(last) + '失败', tone: 'error' } as const;
  if (last?.status === 'cancelled') return { title: '已取消', tone: 'cancelled' } as const;
  if (calls.some(call => call.organ === 'replyer' && attemptTone(call) === 'success')) {
    return live ? { title: '等待投递回执', tone: 'running' } as const : { title: '已生成，未确认送达', tone: 'neutral' } as const;
  }
  if (live?.suggestion?.should_reply || finalPlan?.content.startsWith('建议回复')) {
    return { title: '计划回复', tone: 'neutral' } as const;
  }
  const tool = tools.at(-1);
  if (tool && attemptTone(tool) === 'error') return { title: '工具调用失败', tone: 'error' } as const;
  if (tool?.status === 'cancelled') return { title: '已取消', tone: 'cancelled' } as const;
  if (live) return { title: '正在规划', tone: 'running' } as const;
  return { title: '未见投递回执', tone: 'neutral' } as const;
}

/** A live attempt, a plan and a delivery receipt have different authority. */
export function describeRound(round: NonNullable<ReturnType<typeof latestRound>>, live: LiveRound | null,
  replyMonologues?: ReplyMonologue[]) {
  const { events, messages, id } = round;
  const current = live?.id === id && !live.background_only ? live : null;
  const newest = [...events].reverse();
  const lookup = (key: string) => newest.find(record => record.metadata[key] != null)?.metadata[key];
  const calls: Attempt[] = current?.calls ?? objectEntries(lookup('organ_calls'));
  const tools: Attempt[] = current?.tools ?? objectEntries(lookup('planner_tools'));
  const grouped: Partial<Record<Stage, Attempt[]>> = {};
  for (const call of calls) (grouped[callStage(call)] ??= []).push(call);
  const plans = events.filter(record => ['reply_reference', 'reply_declined', 'planning_interrupted'].includes(record.event_type));
  const finalPlan = newest.find(record => record.event_type === 'reply_reference');
  const decision = plans.at(-1);
  const interrupted = decision?.event_type === 'planning_interrupted';
  const declined = decision?.event_type === 'reply_declined' || decision?.content.startsWith('建议不回复');
  const actions = plans.flatMap(record => visiblePlanActions(objectEntries(record.metadata.actions)));
  const judgments = events.filter(record => record.event_type === 'judgment');
  const suggestion = current?.suggestion;
  // 送达复查的等待或结束也会写入规划记录，独白仍归属本轮最近的有效回复。
  let monologue = suggestion?.should_reply ? suggestion.monologue : undefined;
  if (!monologue?.trim()) {
    const byPlan = new Map(replyMonologues?.map(item => [item.plan_id, item.content]));
    const reply = newest.find(event => event.event_type === 'reply_reference' && byPlan.get(event.id)?.trim());
    monologue = reply && byPlan.get(reply.id);
  }
  const deliveries = deliverySummaries(events.filter(record =>
    record.event_type === 'reply_delivered' || record.event_type === 'reply_delivery_failed'));
  const settled = deliveries.length
    ? deliveries.every(item => item.status !== 'running' && item.status !== 'unknown')
    : interrupted || declined;
  const status = deliveryOutcome(deliveries)
    ?? (interrupted ? { title: '已取消', tone: 'cancelled' } as const
      : declined ? { title: '决定不回复', tone: 'neutral' } as const
      : decision?.content.startsWith('建议等待') ? { title: '稍后再判断', tone: 'neutral' } as const
      : progress(current, calls, tools.length ? tools : actions, finalPlan));
  return {
    status, calls, tools, deliveries, actions, judgments, monologue,
    missingCalls: settled && !calls.length && !tools.length,
    incomingOnly: !current && !events.length,
    decision: decision?.event_type === 'reply_reference' ? undefined : decision?.content,
    reason: suggestion?.reason,
    grouped,
    timings: current?.stage_timings ?? lookup('stage_timings'),
    imageRecall: current ? current.image_recall : lookup('image_recall'),
    background: roundBackground(events, live?.id === id ? live : null, messages.find(message => message.id === id)),
  };
}
