import { QueryClientProvider } from '@tanstack/react-query';
import { renderToStaticMarkup } from 'react-dom/server';
import { expect, test } from 'vitest';
import { createConsoleQueryClient } from '../lib/query';
import { RoundFlow } from './round-flow';
import type { TimelineRecord } from './timeline-data';
import { TimelineItem } from './timeline-item';

function record(id: number, eventType = 'message', extra: Partial<TimelineRecord> = {}): TimelineRecord {
  return { id, time: '2026-11-29T12:00:00+08:00', actor: 'person', actor_id: '合成联系人', event_type: eventType,
    content: `合成记录 ${id}`, visibility: 'user_only', channel: 'qq', metadata: {}, ...extra };
}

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
  const client = createConsoleQueryClient();
  const details = renderToStaticMarkup(<QueryClientProvider client={client}>
    <TimelineItem record={item} inContext={false} feedbackId={null} />
  </QueryClientProvider>);
  expect(details).toMatch(/共享任务图片数.*缓存命中图片数.*实际推理次数.*识图队列已满.*识图提交顺序.*42/);
  expect(details).not.toMatch(/capacity|submission_sequence|cache_hit_count/);
  client.clear();
});
