import { apiData, ApiError } from '../lib/api'

export interface TimelineRecord {
  id: number;
  time: string;
  actor: string;
  actor_id: string;
  event_type: string;
  content: string;
  visibility: string;
  channel: string;
  metadata: Record<string, unknown>;
  round_id?: number;
  recall_feedback_reply_id?: number;
  recall_feedback_available?: boolean;
}

export interface TimelinePage {
  summary: Record<string, string>;
  window_start?: string;
  records: TimelineRecord[];
  next_before_id: number | null;
  since_id: number;
  has_more: boolean;
  reply_monologues?: ReplyMonologue[];
  context: { message_limit: number; boundary_id: number | null; working_memory?: boolean };
}

export interface ReplyMonologue {
  plan_id: number;
  content: string;
}

export const timelineFilters = [
  ['全部', ''],
  ['工具与独白', 'tool_called,inner_monologue'],
  ['回复', 'reply_delivered'],
  ['QQ 空间', 'qzone_feed_read,qzone_action'],
  ['QQ 申请与邀请', 'qq_request'],
  ['规划', 'reply_reference,planning_interrupted,reply_declined,reply_delivery_failed'],
  ['日记与人设', 'diary_written,diary_failed,persona_changed,persona_unchanged,persona_review_failed'],
  ['行动与日程', 'agenda_added,agenda_due,agenda_closed,initiative_considered,initiative_result,exploration_started,exploration_result,interest_changed'],
  ['系统与安全', 'woke_up,shut_down,emergency_stop,emergency_resume,self_check,organ_call_abandoned,organ_call_rejected,organ_call_failed'],
] as const;

const eventNames: Record<string, string> = {
  qq_request: 'QQ 申请与邀请',
  qzone_feed_read: '浏览空间动态', qzone_action: '空间操作',
  message: '对话', woke_up: '醒来', shut_down: '关机', cognitive_state: '状态变化', organ_call_abandoned: '调用放弃',
  emergency_stop: '急停', emergency_resume: '恢复', self_check: '自检', reply_declined: '没有回复', reply_reference: '规划',
  planning_interrupted: '规划中断', background_images: '后台图片描述（并行）',
  reply_delivered: '回复已投递', reply_delivery_failed: '回复投递未确认',
  identity_changed: '设定被改', judgment: '判断', hormone_triggered: '激素', agenda_added: '新增承诺',
  agenda_due: '承诺到期', agenda_closed: '承诺了结', initiative_considered: '考虑主动联系', initiative_result: '主动联系结果',
  interest_changed: '兴趣变化', exploration_started: '开始探索', exploration_result: '探索结果',
  boredom_triggered: '无聊驱动', boredom_relieved: '解闷清零',
  proactive_shared: '主动分享',
  diary_written: '写了日记', diary_failed: '日记没写成', persona_changed: '人设变了', persona_unchanged: '人设没变',
  persona_review_failed: '人设回顾失败', organ_call_rejected: '调用被拒', organ_call_failed: '调用失败',
  recall_feedback: '召回评价', recall_reply_delivered: '召回回复投递', empathy: '共情',
  working_memory_checkpoint: '工作记忆检查点',
  working_memory_summary: '工作记忆滚动摘要',
  tool_called: '工具调用',
  inner_monologue: '内心独白',
  special_contact_changed: '特别关心变化',
};

export function eventName(record: TimelineRecord): string {
  if (record.event_type === 'message' && record.actor === 'me') return '历史回复（未标投递）';
  return eventNames[record.event_type] ?? record.event_type;
}

export function formatRecordTime(time: string): string {
  const date = new Date(time);
  if (Number.isNaN(date.getTime())) return time;
  const clock = [date.getHours(), date.getMinutes()].map(value => String(value).padStart(2, '0')).join(':');
  return `${date.getMonth() + 1}月${date.getDate()}日 ${clock}`;
}

function microseconds(iso: string) {
  // Python timestamps can distinguish records within the same JavaScript millisecond.
  const fraction = iso.match(/\.(\d+)/)?.[1] ?? '';
  return Date.parse(iso) * 1000 + Number(fraction.padEnd(6, '0').slice(3, 6));
}

export function mergeTimelinePages(older: TimelinePage, current: TimelinePage): TimelinePage {
  let start = current.window_start;
  if (older.window_start && (!start || microseconds(older.window_start) > microseconds(start))) {
    start = older.window_start;
  }
  const cutoff = start ? microseconds(start) : undefined;
  const uniqueRecords = new Map<number, TimelineRecord>();
  for (const record of [...older.records, ...current.records]) {
    if (cutoff !== undefined && microseconds(record.time) < cutoff) continue;
    uniqueRecords.set(record.id, record);
  }
  return {
    ...current,
    window_start: start,
    records: [...uniqueRecords.values()].sort((left, right) => left.id - right.id),
    next_before_id: older.next_before_id,
  };
}

export async function readMemoryRecord(id: number, signal: AbortSignal) {
  const { record } = await apiData<{ record: TimelineRecord }>(
    '/api/timeline?memory_record_id=' + id, { signal },
  );
  signal.throwIfAborted();
  if (record?.id !== id) throw new Error('原件编号不匹配。');
  return record;
}

export function readTimeline(
  hours: number, limit: number, signal: AbortSignal, types = '',
  cursor?: { before_id: number } | { since_id: number },
  includeReplyMonologues = false,
): Promise<TimelinePage> {
  const params = new URLSearchParams({ hours: String(hours), limit: String(limit) });
  if (types) params.set('types', types);
  for (const [key, value] of Object.entries(cursor ?? {})) params.set(key, String(value));
  if (includeReplyMonologues) params.set('include_reply_monologues', 'true');
  return apiData<TimelinePage>(`/api/timeline?${params}`, { signal });
}

const MAX_REFRESH_PAGES = 20;

export async function refreshTimeline(
  initial: TimelinePage, hours: number, limit: number, signal: AbortSignal, types = '',
  latestCached: () => TimelinePage | undefined = () => initial,
): Promise<TimelinePage> {
  const appended = [];
  let previousCursor = initial.since_id;
  let delta = await readTimeline(hours, limit, signal, types, { since_id: previousCursor });
  appended.push(...delta.records);
  let pages = 1;
  // 限制最大翻页次数并要求游标严格递增，防止异常响应导致死循环。
  while (delta.has_more && pages < MAX_REFRESH_PAGES && delta.since_id > previousCursor) {
    signal.throwIfAborted();
    previousCursor = delta.since_id;
    delta = await readTimeline(hours, limit, signal, types, { since_id: previousCursor });
    appended.push(...delta.records);
    pages += 1;
  }
  if (delta.since_id < previousCursor) throw new Error('时间线游标已回退，请重新读取。');
  return mergeTimelinePages(latestCached() ?? initial, { ...delta, records: appended });
}

export function accessRevoked(error: unknown): boolean {
  return error instanceof ApiError && (error.status === 401 || error.status === 403 || error.status === 404);
}

export function displayError(error: unknown): string {
  if (error instanceof Error) return error.message;
  return '请求失败。';
}

export const channelNames: Record<string, string> = { web: '网页', terminal: '终端', qq: 'QQ' };

export function summarySource(source: string): { title: string; facts?: { label: string; value: string }[] } {
  if (source === 'all') return { title: '全部经历' };
  if (!source.startsWith('[')) return { title: source };
  try {
    const parsed: unknown = JSON.parse(source);
    if (!Array.isArray(parsed) || !parsed.every(item => item === null || typeof item === 'string')) return { title: source };
    const [, platform, account, kind, recipient, temporaryGroup] = parsed as string[];
    if (!recipient) return { title: source };
    return {
      title: `${kind === 'group' ? '群聊' : '私聊'} ${recipient}`,
      facts: [
        { label: '平台', value: channelNames[platform] ?? platform },
        { label: '账号', value: account },
        { label: '临时群', value: temporaryGroup },
      ].filter(item => item.value),
    };
  } catch {
    return { title: source };
  }
}
