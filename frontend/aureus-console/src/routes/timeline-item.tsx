import { LoadingDots, Badge, Button, ButtonGroup, CardHeading, Disclosure, Facts, RegionFeedback, Stack, StageRow, Text } from '../ui'
import { EventEntry, ExpandableText } from '../ui/EventStream'
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiData } from '../lib/api';
import { queryKeys } from '../lib/query';
import { runActiveRequest } from '../lib/wait';
import { useBotPronoun } from '../lib/auth';
import type { components } from '../lib/generated/api-types';
import { mediaOrigins } from './inbox/inbox-data';
import { ImageRecall } from './monitor/image-recall'
import { durationText, measured, RoundTiming, stageValues, timingLabels } from './round-timing'
import { accessRevoked, channelNames, displayError, eventName, formatRecordTime } from './timeline-data';
import type { TimelineRecord } from './timeline-data';

const actors: Record<string, string> = { user: '你', person: '对方', system: '系统' };
const visibility: Record<string, string> = { private: '仅自己可见', user_only: '仅用户可见', group: '群聊', public: '公开' };
const plannerActions: Record<string, string> = {
  reply: '选择回复', stop: '结束规划', query_memory: '查询记忆', query_image_memory: '查询图片记忆',
  query_meme: '查询梗百科',
  read_platform_history: '读取平台历史',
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
  judgment: '判断结果', plan: '规划建议', elapsed_ms: '耗时', ...timingLabels,
  channel_wait_ms: '通道收件等待',
  expression_recall_ms: '表达召回（其中）', memory_recall_ms: '记忆召回（其中）',
  gateway_wait_ms: '网关许可与安全检查（其中）', bookkeeping_ms: '网关账本与审计收尾（其中）',
  media_wait_ms: '识图等待（其中）', debounce_ms: '消息防抖', media_attempts: '模型尝试',
  image_recall: '图片检索',
  organ_calls: '器官调用', planner_tools: '规划工具', call_details: '调用详情', stage_timings: '本轮阶段计时', segment: '片段',
  current_task: '当前任务', energy_level: '精力', active_hormones: '情绪变化', background_images: '后台图片描述', rating: '评价',
  image_count: '图片数', joined_count: '共享任务图片数', cache_hit_count: '缓存命中图片数', inference_count: '实际推理次数',
  submission_sequence: '识图提交顺序', image_submission_sequence: '识图提交顺序', reason_code: '原因类别',
  label: '名称', organ: '器官', model: '模型', action: '行动', status: '状态', duration_ms: '耗时',
  tool: '工具', scope: '场景',
};
const internalFields = new Set(['outbox_internal', 'in_reply_to', 'recall_source_keys', 'recall_feedback_refs', 'evidence_key']);
const requestKinds: Record<string, string> = { friend: '好友申请', invite: '入群邀请' };
const requestOutcomes: Record<string, string> = {
  accepted: '已接受', rejected: '已拒绝', deferred: '稍后判断', manual: '请在 QQ 处理', failed: '处理失败',
};

export function plannerAction(action: string): string {
  return plannerActions[action] ?? action;
}

export function callStatus(status: string): string {
  return plannerStatuses[status] ?? status;
}

export { durationText }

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
  return <Stack gap="sm">{attempts.map((attempt, index) => {
    const sent = attempt.dispatched === true;
    const count = attempt.images_sent;
    const captions = sent && Array.isArray(attempt.caption_origins) ? attempt.caption_origins : undefined;
    const input = attempt.dispatched === false ? attempt.status === 'running' ? '准备输入中' : '未发给模型'
      : sent && measured(count) ? count ? '图文输入' : '纯文本输入' : undefined;
    return <Facts key={index} items={[
      { label: `第 ${index + 1} 次`, value: modelName ? modelName(attempt.model) : attempt.model },
      { label: '状态', value: callStatus(attempt.status) },
      { label: '模型类型', value: typeof attempt.visual === 'boolean' ? attempt.visual ? '视觉模型' : '纯文本模型' : undefined },
      { label: '实际输入', value: input },
      { label: '附图', value: sent && measured(count) ? `${count} 张` : undefined },
      { label: '其中高清', value: sent && measured(attempt.high_detail_sent) ? `${attempt.high_detail_sent} 张` : undefined },
      { label: '说明来源', value: captions?.length === 0 ? '无图片说明'
        : captions?.map(origin => captionOrigins[origin]).filter(Boolean).join('\n') },
      { label: '识图等待', value: measured(attempt.media_wait_ms) ? `${attempt.media_wait_ms} 毫秒` : undefined },
      { label: '等待结果', value: attempt.wait_outcome && waitOutcomes[attempt.wait_outcome] },
      { label: '跳过原因', value: attempt.skip_reason && skipReasons[attempt.skip_reason] },
      { label: '模型请求', value: sent && measured(attempt.provider_ms) ? `${attempt.provider_ms} 毫秒` : undefined },
    ]} />;
  })}</Stack>;
}

function visibleDetails(value: Record<string, unknown>) {
  return Object.entries(value).filter(([key]) => !internalFields.has(key) && !/(^|_)ids?$/i.test(key));
}

// Only the original timeline details can show older, authorized measurements outside the live schema.
function timelineStages(value: unknown) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return [];
  return stageValues(value, visibleDetails(value as Record<string, unknown>));
}

function DetailValue({ value, field }: { value: unknown; field?: string }) {
  if (value === null || value === undefined) return '—';
  if (field === 'media_attempts') return <MediaAttempts value={value} />;
  if (field === 'image_recall') return <ImageRecall value={value} />;
  if (field === 'stage_timings') return <Facts items={timelineStages(value)} />;
  if (field === 'media_wait_ms' && typeof value === 'number') return `${value} 毫秒`;
  if (typeof value === 'boolean') return value ? '是' : '否';
  if (Array.isArray(value)) return value.length ? <Stack gap="sm">{value.map((item, index) =>
    <Stack key={index} gap="xs"><DetailValue value={item} /></Stack>)}</Stack> : '—';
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
  return <Facts items={rows.map(([key, value]) => ({
    label: detailLabels[key] ?? key.replaceAll('_', ' '), value: <DetailValue value={value} field={key} />,
  }))} />;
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
  const error = update.error ?? evidence.error;
  return <Disclosure summary="评价召回依据" onToggle={event => setOpen(event.currentTarget.open)}>
    {open && <Stack>
      <RegionFeedback operation="召回评价" announcement={error ? 'alert' : 'status'}
        phase={error ? 'error' : evidence.isPending ? 'pending' : 'idle'}
        message={error ? displayError(error) : evidence.isPending ? <LoadingDots label="正在读取评价…" inline /> : undefined}
        action={error ? { label: '重新读取', disabled: evidence.isFetching || update.isPending, onClick: () => {
          update.reset();
          void evidence.refetch();
        } } : undefined} />
      {items?.map(item => <Stack gap="xs" key={item.key}>
        <CardHeading title={item.label} status={<Text role="status">
          {item.rating === 'useful' ? '已标有用' : item.rating === 'not_useful' ? '已标无用' : '未评价'}
        </Text>} />
        <ButtonGroup aria-label={item.label}>{ratings.map(([label, rating]) => <Button
          size="sm" key={label} disabled={update.isPending || item.rating === rating}
          onClick={() => update.mutate({ evidenceKey: item.key, rating })}>{label}</Button>)}</ButtonGroup>
      </Stack>)}
    </Stack>}
  </Disclosure>;
}

export function TimelineItem({ record, inContext, feedbackId }: {
  record: TimelineRecord; inContext: boolean; feedbackId: number | null;
}) {
  const botPronoun = useBotPronoun();
  const actor = record.actor === 'me' ? botPronoun : actors[record.actor] ?? record.actor;
  const { actions: rawActions, total_first_token_ms: first, total_end_to_end_ms: end, ...metadata } = record.metadata;
  const actions = objectEntries(rawActions);
  const showPlan = record.event_type === 'reply_reference' && actions.length > 0;
  const hasPlanText = showPlan && Boolean(record.content.trim());
  const content = showPlan ? '本轮行动记录' : record.content || '（没有正文）';
  const details = visibleDetails(metadata).filter(([key, value]) => {
    if (key === 'stage_timings') return timelineStages(value).length > 0;
    if (key === 'organ_calls' || key === 'planner_tools') return value != null && (!Array.isArray(value) || value.length > 0);
    return true;
  }).map(([key, value]): [string, unknown] => {
    if (record.event_type === 'qq_request') {
      if (key === 'kind') return ['请求类型', requestKinds[String(value)] ?? value];
      if (key === 'outcome') return ['处理结果', requestOutcomes[String(value)] ?? value];
    }
    return [key, value];
  });
  const reportNoCalls = ['reply_delivered', 'reply_reference', 'reply_declined', 'reply_delivery_failed', 'planning_interrupted']
    .includes(record.event_type) && !objectEntries(metadata.organ_calls).length && !objectEntries(metadata.planner_tools).length;
  const extraCount = Number(hasPlanText) + Number(measured(first)) + Number(measured(end));
  if (reportNoCalls && (details.length || extraCount)) details.push(['call_details', '没有调用记录']);
  const detailCount = details.length + extraCount;
  return <EventEntry entry={record.id} highlighted={inContext} title={eventName(record)}
    badge={<Badge>{visibility[record.visibility] ?? record.visibility}</Badge>}
    timestamp={record.time} timeLabel={formatRecordTime(record.time)}
    meta={[record.actor_id ? actor + '（' + record.actor_id + '）' : actor,
      channelNames[record.channel] ?? record.channel, '#' + record.id]}>
    <ExpandableText text={content} />
    {actions.map((action, index) => <StageRow key={index} label={plannerAction(String(action.action))}
      status={callStatus(String(action.status))} reason={typeof action.reason === 'string' ? action.reason : undefined} />)}
    {detailCount > 0 && <Disclosure summary={`详细信息（${detailCount} 项）`}>
      <RoundTiming label={record.round_id != null ? `轮次 #${record.round_id}` : '计时说明'} first={first} end={end} />
      {hasPlanText && <Facts items={[{ label: '规划内容', value: <Text preserve>{record.content}</Text> }]} />}
      <DetailList rows={details} />
    </Disclosure>}
    {feedbackId !== null && <RecallFeedback replyId={feedbackId} />}
  </EventEntry>;
}
