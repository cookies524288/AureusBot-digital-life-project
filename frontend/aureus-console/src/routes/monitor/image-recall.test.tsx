import { QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'
import { createConsoleQueryClient } from '../../lib/query'
import type { LiveRound } from '../live-round-data'
import { RoundFlow } from '../round-flow'
import type { TimelineRecord } from '../timeline-data'
import { plannerAction, TimelineItem } from '../timeline-item'
import { ImageRecall } from './image-recall'

const trace: NonNullable<LiveRound['image_recall']> = {
  status: 'ok', visual_status: 'unavailable', queries: 3, exact_candidates: 2, visual_candidates: 0, targets: 1,
  excluded: [{ reason: 'current_turn', count: 1 }], elapsed_ms: 38, fit_ms: 5, late: true, reused: 2, attempts: 0,
  planner: ['001122334455', 'aabbccddeeff'], replyer: ['001122334455'], planner_chars: 220, replyer_chars: 110,
}
const round: LiveRound = {
  id: 3, conversation: null, started_at: null, suggestion: null, total_first_token_ms: null,
  calls: [], tools: [], stage_timings: {}, image_recall: trace,
}
const record: TimelineRecord = {
  id: 4, round_id: 3, event_type: 'reply_reference', metadata: { image_recall: trace },
  time: '2026-11-29T12:00:00+08:00', actor: 'me', actor_id: '', content: '合成回复', visibility: 'group', channel: 'qq',
}

test('实时轮次、历史轮次和时间线详情共用实际引用和耗时', () => {
  expect(plannerAction('query_image_memory')).toBe('查询图片记忆')
  const client = createConsoleQueryClient()
  const views = [
    <RoundFlow records={[]} live={round} />,
    <RoundFlow records={[record]} live={null} />,
    <QueryClientProvider client={client}><TimelineItem record={record} inContext={false} feedbackId={null} /></QueryClientProvider>,
  ]
  for (const view of views) {
    const html = renderToStaticMarkup(view)
    expect(html).toMatch(/图片记忆.*找到匹配.*结果晚到.*<\/summary>/)
    for (const [label, value] of [
      ['查询', '3 次'], ['同图候选', '2'], ['相似候选', '0'], ['有效关联', '1'], ['排除本轮图片', '1'],
      ['检索', '38 毫秒'], ['整理输入', '5 毫秒'], ['复用', '2 次'], ['额外模型请求', '0 次'],
      ['规划引用字数', '220 字'], ['规划引用', '001122334455\naabbccddeeff'], ['回复引用字数', '110 字'],
      ['回复引用', '001122334455'], ['相似图片索引', '不可用'],
    ]) expect(html).toContain(`<dt>${label}</dt><dd>${value}</dd>`)
    expect(html).not.toMatch(/image_recall|exact_candidates|visual_status|current_turn/)
  }
  client.clear()
})

test('旧记录和不完整字段不冒充未命中，未知原因和原件定位无法展示', () => {
  const legacy = renderToStaticMarkup(<RoundFlow records={[{ ...record, metadata: {} }]} live={null} />)
  expect(legacy).not.toContain('图片记忆')
  const html = renderToStaticMarkup(<ImageRecall value={{
    status: 'waiting', excluded: [{ reason: 'private', count: 1 }], replyer: ['private'], path: 'private',
  }} />)
  expect(html).toContain('等待本地检索')
  expect(html).not.toMatch(/private|没有匹配|未引用|查询|<details/)
  const zero = renderToStaticMarkup(<ImageRecall value={{ status: 'empty', queries: 0, planner: [] }} />)
  expect(zero).toContain('<dt>查询</dt><dd>0 次</dd>')
  expect(zero).toContain('<dt>规划引用</dt><dd>未引用</dd>')
  expect(zero).not.toContain('回复引用')
})

test.each([
  ['empty', '没有匹配'], ['timeout', '本次请求前未就绪'], ['failed', '检索失败'], ['cancelled', '已取消'],
])('区分检索状态 %s', (status, label) => {
  expect(renderToStaticMarkup(<ImageRecall value={{ status }} />)).toContain(label)
})
