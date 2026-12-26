import { Badge, Button } from '../ui'
import { useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiData } from '../lib/api';
import { queryKeys } from '../lib/query';
import { runActiveRequest } from '../lib/wait';
import { useBotPronoun } from '../lib/auth';
import type { components } from '../lib/generated/api-types';
import { mediaOrigins } from './inbox/inbox-data';
import { accessRevoked, channelNames, displayError, eventName, formatRecordTime } from './timeline-data';
import type { TimelineRecord } from './timeline-data';

const actors: Record<string, string> = { user: '你', person: '对方', system: '系统' };
const visibility: Record<string, string> = { private: '仅自己可见', user_only: '仅用户可见', group: '群聊', public: '公开' };
const plannerActions: Record<string, string> = {
  reply: '选择回复', stop: '结束规划', query_memory: '查询记忆', read_platform_history: '读取平台历史',
  read_merged_forward: '展开合并转发',
  propose_platform_history_cleanup: '预览历史清理', inbox_attention: '收件箱关注', planner: '规划器',
  replyer: '回复器', review: '二次审视', subagent: '派发子代理', unknown_tool: '未知工具',
  subagent_status: '查看子代理状态', subagent_cancel: '终止子代理',
  qq_list_conversations: '查看 QQ 会话列表', web_list_conversations: '查看网页会话列表',
  enter_conversation: '进入会话', leave_conversation: '退出会话',
  qq_poke: '戳一戳', qq_react: '贴表情回应', qq_recall: '撤回消息', qq_send_face: '发送 QQ 表情',
  qq_send_asset: '发送素材', qq_resend_image: '重发原图', qq_send_like: '资料卡点赞',
  qq_open_private_chat: '打开群成员私聊',
  qq_plus_one: '+1 复读',
  qq_group_ban: '群禁言',
  qq_group_kick: '移出群聊',
};
const plannerStatuses: Record<string, string> = {
  requested: '已请求', rejected: '已拒绝', not_run: '未执行', failed: '失败', completed: '完成', running: '调用中',
  succeeded: '成功', success: '成功', cancelled: '已取消',
};
const detailLabels: Record<string, string> = {
  channel: '来源通道', message_type: '会话类型', sender_name: '发送者', person_name: '联系人', source: '来源',
  source_timestamp: '来源时间', summary: '摘要', result: '结果', changed: '改动', reason: '依据', failure: '失败原因',
  judgment: '判断结果', plan: '规划建议', elapsed_ms: '耗时', total_first_token_ms: '本轮总用时',
  channel_wait_ms: '通道收件等待', total_end_to_end_ms: '通道收件至首次投递',
  expression_recall_ms: '表达召回（其中）', memory_recall_ms: '记忆召回（其中）',
  gateway_wait_ms: '网关许可与安全检查（其中）', bookkeeping_ms: '网关账本与审计收尾（其中）',
  media_wait_ms: '识图等待（其中）', debounce_ms: '消息防抖', media_attempts: '模型尝试',
  organ_calls: '器官调用', planner_tools: '规划工具', call_details: '调用详情', stage_timings: '本轮阶段计时', segment: '片段',
  current_task: '当前任务', energy_level: '精力', active_hormones: '情绪变化', background_images: '后台图片描述', rating: '评价',
  image_count: '图片数', joined_count: '共享任务图片数', cache_hit_count: '缓存命中图片数', inference_count: '实际推理次数',
  submission_sequence: '识图提交顺序', image_submission_sequence: '识图提交顺序', reason_code: '原因类别',
  label: '名称', organ: '器官', model: '模型', action: '行动', status: '状态', duration_ms: '耗时',
  tool: '工具', scope: '场景',
};
const internalFields = new Set(['outbox_internal', 'in_reply_to', 'recall_source_keys', 'recall_feedback_refs', 'evidence_key']);

export function plannerAction(action: string): string {
  return plannerActions[action] ?? action;
}

export function callStatus(status: string): string {
  return plannerStatuses[status] ?? status;
}

export function durationText(milliseconds: number): string {
  return milliseconds >= 1000 ? `${(milliseconds / 1000).toFixed(2)} 秒` : `${Math.round(milliseconds)} 毫秒`;
}

export function objectEntries(value: unknown): Record<string, unknown>[] {
  return Array.isArray(value) ? value.filter((item): item is Record<string, unknown> =>
    typeof item === 'object' && item !== null && !Array.isArray(item)) : [];
}

const waitOutcomes: Record<components['schemas']['MediaWaitOutcome'], string> = {
  waiting: '等待中', ready: '已就绪', timed_out: '已超时', skipped: '已跳过',
  invalidated: '已作废', cancelled: '已取消',
};
const skipReasons: Record<components['schemas']['MediaSkipReason'], string> = {
  visual: '视觉模型无需等待', disabled: '等待上限为零', serial: '串行调用优先处理前台请求',
  unavailable: '缺少视觉模型', unrelated: '输入中没有本轮待识别图片', resolved: '已有可用说明',
  not_admitted: '暂无可独立完成的识图任务', used: '本轮已等待过', restart: '规划重开不再等待',
  deadline: '本轮已到截止时间', failed: '识图失败',
};
const captionOrigins: Record<components['schemas']['CaptionOrigin'], string> = {
  ...mediaOrigins, similar: '相似图片提示（未确认）', handoff: '规划器转述',
};

export function MediaAttempts({ value, modelName }: { value: unknown; modelName?: (name: string) => string }) {
  const attempts = objectEntries(value) as components['schemas']['LiveMediaAttempt'][];
  if (!attempts.length) return null;
  return <>{attempts.map((attempt, index) => {
    const sent = attempt.dispatched;
    const count = attempt.images_sent;
    const captions = sent && attempt.caption_origins?.map(origin => captionOrigins[origin]).filter(Boolean);
    const input = [
      attempt.visual ? '视觉模型' : '纯文本模型',
      !sent && (attempt.status === 'running' ? '准备输入中' : '未发给模型'),
      sent && typeof count === 'number' && (count ? `图文输入 · 附图 ${count} 张` : '纯文本输入 · 附图 0 张'),
      captions && (captions.length ? `说明来源 · ${captions.join('、')}` : '无图片说明'),
    ];
    const timing = [
      typeof attempt.media_wait_ms === 'number' && `识图等待 ${attempt.media_wait_ms} 毫秒`,
      attempt.wait_outcome && waitOutcomes[attempt.wait_outcome],
      attempt.skip_reason && skipReasons[attempt.skip_reason],
      sent && typeof attempt.provider_ms === 'number' && `模型请求 ${attempt.provider_ms} 毫秒`,
    ];
    return <div key={index} className="console-media-attempt">
      <p>第 {index + 1} 次 · {modelName ? modelName(attempt.model) : attempt.model} · {callStatus(attempt.status)}</p>
      <p>{input.filter(Boolean).join(' · ')}</p>
      {timing.some(Boolean) && <p>{timing.filter(Boolean).join(' · ')}</p>}
    </div>;
  })}</>;
}

function visibleDetails(value: Record<string, unknown>) {
  return Object.entries(value).filter(([key]) => !internalFields.has(key) && !/(^|_)ids?$/i.test(key));
}

function DetailValue({ value, field }: { value: unknown; field?: string }) {
  if (value === null || value === undefined) return '—';
  if (field === 'media_attempts') return <MediaAttempts value={value} />;
  if (field === 'media_wait_ms' && typeof value === 'number') return `${value} 毫秒`;
  if (typeof value === 'boolean') return value ? '是' : '否';
  if (Array.isArray(value)) return value.length ? <ul>{value.map((item, index) => <li key={index}><DetailValue value={item} /></li>)}</ul> : '—';
  if (typeof value === 'object') return <DetailList rows={visibleDetails(value as Record<string, unknown>)} />;
  if (typeof value === 'number' && field?.endsWith('_ms')) return durationText(value);
  if (typeof value === 'number' && field === 'energy_level') return `${Math.round(value * 100)}%`;
  if (field === 'channel') return channelNames[String(value)] ?? String(value);
  if (field === 'reason_code' && value === 'capacity') return '识图队列已满';
  if (field === 'status') return callStatus(String(value));
  if (field === 'action') return plannerAction(String(value));
  return String(value);
}

function DetailList({ rows }: { rows: [string, unknown][] }) {
  return <dl className="console-timeline-details">
    {rows.map(([key, value]) => <div key={key}>
      <dt>{detailLabels[key] ?? key.replaceAll('_', ' ')}</dt>
      <dd><DetailValue value={value} field={key} /></dd>
    </div>)}
  </dl>;
}

type Rating = 'useful' | 'not_useful' | null;
interface EvidenceRating { key: string; label: string; rating: Rating }
const ratings = [['有用', 'useful'], ['无用', 'not_useful'], ['撤销评价', null]] as const;

function RecallFeedback({ replyId }: { replyId: number }) {
  const [open, setOpen] = useState(false);
  const client = useQueryClient();
  const path = `/api/timeline/${replyId}/recall-feedback`;
  const key = [...queryKeys.timeline, 'recall-feedback', replyId];
  const evidence = useQuery({ queryKey: key, queryFn: ({ signal }) => apiData<EvidenceRating[]>(path, { signal }), enabled: open });
  const update = useMutation({
    mutationFn: ({ evidenceKey, rating }: { evidenceKey: string; rating: Rating }) => runActiveRequest(
      () => apiData<{ rating: Rating }>(path, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ evidence_key: evidenceKey, rating }),
      }), 'save',
    ),
    onSuccess: (result, { evidenceKey }) => {
      client.setQueryData<EvidenceRating[]>(key, previous => previous?.map(item => item.key === evidenceKey
        ? { ...item, rating: result.rating } : item));
    },
    onError: async error => {
      if (!accessRevoked(error)) return;
      const query = client.getQueryCache().find({ queryKey: key, exact: true });
      await client.cancelQueries({ queryKey: key, exact: true });
      if (query && client.getQueryCache().find({ queryKey: key, exact: true }) === query) {
        query.setState({ data: undefined, dataUpdatedAt: 0, error, status: 'error' });
      }
    },
  });
  const items = accessRevoked(evidence.error) || accessRevoked(update.error) ? undefined : evidence.data;
  return <details className="console-record-disclosure" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>评价召回依据</summary>
    {open && <>
      {evidence.isPending && <p role="status">正在读取评价…</p>}
      {(update.error || evidence.error) && <p role="alert">{displayError(update.error ?? evidence.error)}</p>}
      {items?.map(item => <div className="console-record-evidence" key={item.key}>
        <strong>{item.label}</strong>
        <span role="status">{item.rating === 'useful' ? '已标有用' : item.rating === 'not_useful' ? '已标无用' : '未评价'}</span>
        <div className="console-page-controls">{ratings.map(([label, rating]) => <Button
          size="sm" key={label} type="button" disabled={update.isPending || item.rating === rating}
          onClick={() => update.mutate({ evidenceKey: item.key, rating })}>{label}</Button>)}</div>
      </div>)}
    </>}
  </details>;
}

export function TimelineItem({ record, inContext, feedbackId }: {
  record: TimelineRecord; inContext: boolean; feedbackId: number | null;
}) {
  const [expanded, setExpanded] = useState(false);
  const body = useRef<HTMLParagraphElement>(null);
  const botPronoun = useBotPronoun();
  const actor = record.actor === 'me' ? botPronoun : actors[record.actor] ?? record.actor;
  const { actions: rawActions, ...metadata } = record.metadata;
  const actions = objectEntries(rawActions);
  const showPlan = record.event_type === 'reply_reference' && actions.length > 0;
  const content = showPlan ? '本轮行动记录' : record.content || '（没有正文）';
  const preview = Array.from(content).slice(0, 160).join('').split('\n').slice(0, 3).join('\n');
  const truncated = preview !== content;
  const details = visibleDetails(metadata);
  const reportNoCalls = ['reply_delivered', 'reply_reference', 'reply_declined', 'reply_delivery_failed', 'planning_interrupted']
    .includes(record.event_type) && !objectEntries(metadata.organ_calls).length && !objectEntries(metadata.planner_tools).length;
  if (reportNoCalls) details.push(['call_details', '没有调用记录']);
  return <article className="console-timeline-item" data-record-id={record.id} data-in-context={inContext || undefined}>
    <div className="console-record-header">
      <strong>{eventName(record)}</strong>
      <Badge className="console-record-visibility">{visibility[record.visibility] ?? record.visibility}</Badge>
    <div className="console-record-meta">
      <time dateTime={record.time}>{formatRecordTime(record.time)}</time>
      <span>{actor}{record.actor_id && `（${record.actor_id}）`}</span>
      {record.channel && <span>{channelNames[record.channel] ?? record.channel}</span>}
      <span>#{record.id}</span>
    </div></div>
    <p ref={body} className={expanded ? 'console-record-content ui-anim-reveal' : 'console-record-content'}
      id={`console-record-${record.id}`}>
      {expanded || !truncated ? content : `${preview}…`}
    </p>
    {truncated && <Button size="sm" type="button" aria-controls={`console-record-${record.id}`}
      aria-expanded={expanded} onClick={() => {
        if (!expanded && body.current) body.current.style.setProperty('--motion-expand-from', `${body.current.offsetHeight}px`);
        setExpanded(!expanded);
      }}>{expanded ? '收起正文' : '展开正文'}</Button>}
    {actions.length > 0 && <ol className="console-record-actions">
      {actions.map((action, index) => <li key={index}>
        <strong>{plannerAction(String(action.action))} · {callStatus(String(action.status))}</strong>
        {typeof action.reason === 'string' && action.reason && <div>依据或结果：{action.reason}</div>}
      </li>)}
    </ol>}
    {(details.length > 0 || showPlan) && <details className="console-record-disclosure">
      <summary>详细信息（{details.length + Number(showPlan)} 项）</summary>
      {showPlan && <p className="console-record-content">规划内容：{record.content}</p>}
      <DetailList rows={details} />
    </details>}
    {feedbackId !== null && <RecallFeedback replyId={feedbackId} />}
  </article>;
}
