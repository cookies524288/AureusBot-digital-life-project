import { QueryClientProvider } from '@tanstack/react-query';
import { renderToStaticMarkup } from 'react-dom/server';
import { expect, test } from 'vitest';
import { createConsoleQueryClient } from '../lib/query';
import { RoundFlow } from './round-flow';
import type { LiveRound } from './live-round-data';
import type { TimelineRecord } from './timeline-data';
import { TimelineItem } from './timeline-item';

function record(id: number, eventType = 'message', extra: Partial<TimelineRecord> = {}): TimelineRecord {
  return { id, time: '2026-11-29T12:00:00+08:00', actor: 'person', actor_id: '合成联系人', event_type: eventType,
    content: `合成记录 ${id}`, visibility: 'user_only', channel: 'qq', metadata: {}, ...extra };
}

function detail(item: TimelineRecord) {
  const client = createConsoleQueryClient();
  const html = renderToStaticMarkup(<QueryClientProvider client={client}>
    <TimelineItem record={item} inContext={false} feedbackId={null} />
  </QueryClientProvider>);
  client.clear();
  return html;
}

test('同一次调用的文字尝试、视觉回退和各自的请求耗时在实时轮次和历史详情一致', () => {
  const call: LiveRound['calls'][number] = { organ: 'planner', model: '模型乙', label: '规划', status: 'completed',
    duration_ms: 2500, reason: '', media_attempts: [
      { model: '模型甲', status: 'failed', visual: false, dispatched: true, images_sent: 0, provider_ms: 175,
        media_wait_ms: 2000, wait_outcome: 'timed_out', caption_origins: ['similar', 'handoff'] },
      { model: '模型乙', status: 'completed', visual: true, dispatched: true, images_sent: 2, provider_ms: 325,
        media_wait_ms: 0, wait_outcome: 'skipped', skip_reason: 'visual', caption_origins: ['exact', 'direct', 'legacy'] },
    ] };
  const stages = { media_wait_ms: 2000, debounce_ms: 500 };
  const live: LiveRound = { id: 10, conversation: null, tools: [], calls: [call], stage_timings: stages,
    total_first_token_ms: null, suggestion: null, started_at: null };
  const historical = record(11, 'reply_delivered', { round_id: 10, metadata: { stage_timings: stages, organ_calls: [call] } });
  const history = detail(historical);
  expect(history).toMatch(/识图等待（其中）.*2000 毫秒.*消息防抖.*500 毫秒/);
  for (const html of [history, renderToStaticMarkup(<RoundFlow live={live} records={[record(10)]} />),
    renderToStaticMarkup(<RoundFlow live={null} records={[record(10), historical]} />)]) {
    expect(html).toMatch(/第 1 次 · 模型甲 · 失败.*纯文本模型.*纯文本输入 · 附图 0 张.*相似图片提示（未确认）.*规划器转述/);
    expect(html).toMatch(/识图等待 2000 毫秒 · 已超时 · 模型请求 175 毫秒/);
    expect(html).toMatch(/第 2 次 · 模型乙 · 完成.*视觉模型.*图文输入 · 附图 2 张.*相同原图的说明.*视觉模型识别.*来源未核实/);
    expect(html).toContain('识图等待 0 毫秒 · 已跳过 · 视觉模型无需等待 · 模型请求 325 毫秒');
    expect(html).not.toMatch(/provider_ms|media_attempts|skip_reason|timed_out|caption_origins|wait_outcome/);
  }
});

test('每轮只计一次等待，重试展现已用额度和实际请求时长', () => {
  const attempt = { model: '[供应方]模型甲', visual: false, status: 'completed' as const, dispatched: true, images_sent: 0,
    caption_origins: ['direct' as const], media_wait_ms: 1300, wait_outcome: 'ready' as const, provider_ms: 300 };
  const live: LiveRound = { id: 10, conversation: null, started_at: null, suggestion: null, tools: [],
    stage_timings: { media_wait_ms: 1300 }, total_first_token_ms: null,
    calls: [{ organ: 'planner', model: '模型甲', status: 'completed', duration_ms: 1900, label: '规划', reason: '',
      media_attempts: [{ ...attempt, status: 'failed' }, { ...attempt, wait_outcome: 'skipped', media_wait_ms: 0, skip_reason: 'used' }] }] };
  const html = renderToStaticMarkup(<RoundFlow live={live} records={[record(10)]} />);
  expect(html).toContain('识图等待 1300 毫秒 · 已就绪 · 模型请求 300 毫秒');
  expect(html).toContain('识图等待 0 毫秒 · 已跳过 · 本轮已等待过');
  expect(html).toContain('其中识图等待 1300 毫秒');
  expect(html).not.toContain('供应方');
});

test.each([['waiting', '等待中'], ['cancelled', '已取消'], ['invalidated', '已作废']])(
  '准备时%s 的记录不推测已发送图片数量和模型请求耗时', (wait_outcome, label) => {
    const attempt = { model: '合成路线', visual: false, dispatched: false, status: wait_outcome === 'waiting' ? 'running' : 'cancelled',
      wait_outcome, media_wait_ms: 230 };
    const html = detail(record(10, 'planning_interrupted', { metadata: { organ_calls: [{ media_attempts: [attempt] }] } }));
    expect(html).toContain(`识图等待 230 毫秒 · ${label}`);
    expect(html).toContain(wait_outcome === 'waiting' ? '准备输入中' : '未发给模型');
    expect(html).not.toMatch(/附图|模型请求|说明来源/);
  });

test('旧轮次不补计时，视觉路线没有附图时按实际输入展示', () => {
  const old = detail(record(11, 'reply_delivered', { metadata: { organ_calls: [{ model: '合成旧模型', duration_ms: 240 }] } }));
  expect(old).toMatch(/合成旧模型.*240 毫秒/);
  expect(old).not.toMatch(/识图等待|附图|模型请求|无图片说明/);
  const attempt = { model: '合成路线', visual: true, dispatched: true, status: 'completed', images_sent: 0,
    caption_origins: ['catalog', 'labels'], media_wait_ms: 0, wait_outcome: 'skipped', skip_reason: 'visual' };
  const html = detail(record(12, 'reply_delivered', { metadata: { organ_calls: [{ media_attempts: [attempt] }] } }));
  expect(html).toMatch(/视觉模型.*纯文本输入.*附图 0 张.*表情资料库.*仅有标签/);
});

test('旧后台记录保留原耗时和说明，不推算共享、缓存或推理次数', () => {
  const records = [record(10), record(11, 'reply_delivered', { round_id: 10 }),
    record(12, 'background_images', { round_id: 10, metadata: { background_images: {
      status: 'completed', image_count: 3, duration_ms: 1620, reason: '原始记录',
    } } })];
  const html = renderToStaticMarkup(<RoundFlow records={records} live={null} />);
  expect(html).toMatch(/3 张.*1.62 秒.*原始记录/);
  expect(html).not.toMatch(/实际推理|共享任务|缓存命中/);
});

test('共享、缓存和真实推理分开显示，晚到事件不能覆盖同号轮次的新任务', () => {
  const conversation = { platform: 'qq', account_id: 'bot', kind: 'private', recipient_id: 'person', temporary_group_id: 'a' };
  const running = { conversation, visibility: 'private' as const, round_id: 10, submission_sequence: 4, status: 'running' as const,
    image_count: 3, joined_count: 2, cache_hit_count: 1, inference_count: 0, reason: '', duration_ms: null };
  const live = { id: 10, conversation, calls: [], tools: [], suggestion: null, started_at: null, stage_timings: {},
    total_first_token_ms: null, image_submission_sequence: 4, background_images: running };
  const completed = (id: number, fields: Record<string, unknown>) => record(id, 'background_images', {
    round_id: 10, metadata: { background_images: { ...running, status: 'completed', ...fields } },
  });
  const previous = completed(16, { submission_sequence: 3, reason: '上一项任务的晚到结果' });
  const finished = completed(15, { inference_count: 1, reason: '本次终态' });
  const other = completed(17, { conversation: { ...conversation, temporary_group_id: 'b' }, reason: '另一会话' });
  const events = [record(10), record(12, 'reply_delivered', { round_id: 10, metadata: {
    channel: 'qq', account_id: 'bot', message_type: 'private', recipient_id: 'person', temporary_group_id: 'a',
  } })];
  const current = renderToStaticMarkup(<RoundFlow records={[...events, previous, other]} live={live} />);
  expect(current).toMatch(/实际推理 0 次.*共享任务 2 张.*缓存命中 1 张/);
  expect(current).not.toMatch(/上一项任务|另一会话/);
  for (const snapshot of [live, null]) {
    const html = renderToStaticMarkup(<RoundFlow records={[...events, finished, previous, other]} live={snapshot} />);
    expect(html).toMatch(/已完成.*实际推理 1 次.*本次终态/);
    expect(html).not.toMatch(/上一项任务|另一会话/);
  }
  const pending = record(18, 'reply_delivered', { round_id: 10, metadata: { image_submission_sequence: 5 } });
  const pendingHtml = renderToStaticMarkup(<RoundFlow records={[...events, pending, previous]} live={null} />);
  expect(pendingHtml).not.toContain('上一项任务');
  const standalone = renderToStaticMarkup(<RoundFlow records={[record(23)]} live={{ ...live, background_only: true }} />);
  expect(standalone).toMatch(/后台图片描述 · 轮次 #10.*实际推理 0 次/);
  const collision = { ...conversation, temporary_group_id: 'b' };
  const separate = { ...live, conversation: collision, background_only: true as const,
    background_images: { ...running, conversation: collision, reason: '非本轮的另一会话' } };
  const anchored = [record(10, 'message', { metadata: events[1].metadata }), record(11, 'reply_delivered', { round_id: 10 })];
  for (const records of [events, anchored]) {
    const html = renderToStaticMarkup(<RoundFlow records={[...records, finished, other]} live={separate} />);
    expect(html).toContain('本次终态');
    expect(html).not.toContain('另一会话');
  }
});

test('拒绝进入已满队列的任务显示原因，时间线不把提交顺序当成轮次或账号', () => {
  const item = record(14, 'background_images', { round_id: 10, metadata: { background_images: {
    status: 'failed', image_count: 0, joined_count: 0, cache_hit_count: 0, inference_count: 0,
    reason_code: 'capacity', submission_sequence: 42,
  } } });
  const html = renderToStaticMarkup(<RoundFlow records={[record(10), record(11, 'reply_delivered', { round_id: 10 }), item]} live={null} />);
  expect(html).toMatch(/轮次 #10.*实际推理 0 次.*识图队列已满/);
  const details = detail(item);
  expect(details).toMatch(/共享任务图片数.*缓存命中图片数.*实际推理次数.*识图队列已满.*识图提交顺序.*42/);
  expect(details).not.toMatch(/capacity|submission_sequence|cache_hit_count/);
});
