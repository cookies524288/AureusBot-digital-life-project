import { QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { createConsoleLive } from '../lib/console-live'
import { createConsoleQueryClient } from '../lib/query'
import { InboxActivity } from './inbox/inbox-activity'
import { activityKeys } from './inbox/inbox-activity-refresh'
import { conversationId } from './inbox/inbox-data'
import { RoundFlow } from './round-flow'
import type { TimelineRecord } from './timeline-data'

function receipt(segment: number, failure = '', reply = 20): TimelineRecord {
  return { id: reply + segment, time: '2026-12-09T10:00:00Z', round_id: 10, channel: 'qq',
    actor: 'me', actor_id: '', visibility: 'group', content: failure || 'synthetic text',
    event_type: failure ? 'reply_delivery_failed' : 'reply_delivered',
    metadata: { reply_id: reply, segment, segment_total: 3 } }
}

function render(records: TimelineRecord[], inbox: boolean) {
  if (!inbox) return renderToStaticMarkup(<RoundFlow records={records} live={null} />)
  const client = createConsoleQueryClient()
  const entry = { key: { platform: 'qq', account_id: 'bot', kind: 'group', recipient_id: 'room', temporary_group_id: null },
    name: 'synthetic', unread_count: 0, last_message_id: 1, conversation_affinity: 0, last_timestamp: records[0].time }
  client.setQueryData(activityKeys(conversationId(entry))[0], { records })
  const markup = renderToStaticMarkup(<QueryClientProvider client={client}>
    <InboxActivity entry={entry} live={createConsoleLive().live} setTyping={() => undefined} onDenied={() => undefined} />
  </QueryClientProvider>)
  client.clear()
  return markup
}

test('回复生成后仍等待实际投递证据', () => {
  const html = renderToStaticMarkup(<RoundFlow records={[]} live={{ id: 10, tools: [], total_first_token_ms: null,
    started_at: null, stage_timings: {}, conversation: null, suggestion: null, total_end_to_end_ms: null,
    calls: [{ organ: 'replyer', status: 'completed', label: 'replyer', model: '', duration_ms: 10, reason: '' }] }} />)
  expect(html).toContain('等待投递回执')
  expect(html).not.toContain('已送达')
})

test.each([false, true])('分段投递按回复独立结算，收件箱视图 %s', inbox => {
  const first = render([receipt(1)], inbox)
  expect(first).toContain('投递中（已送达 1/3，待确认 2）')
  expect(first).not.toContain('没有调用记录')
  const partial = [receipt(3, '拒绝'), receipt(2), receipt(1), receipt(1)]
  const html = render([...partial, receipt(1, '', 30)], inbox)
  expect(html).toContain('回复 #20 · 部分送达（已送达 2/3，失败 1）')
  expect(html).toContain('回复 #30 · 投递中（已送达 1/3，待确认 2）')
  expect(html).not.toContain('未送达')
  expect(render([receipt(3), receipt(1), receipt(2)], inbox)).toContain('全部送达（已送达 3/3）')
  expect(render([1, 2, 3].map(part => receipt(part, '失败')), inbox)).toContain('投递失败')
  expect(render([1, 2, 3].map(part => receipt(part, '第 ' + part + '/3 段：还在等待的回复分段已取消，未投递。')), inbox)).toContain('已取消')
  expect(render([1, 2, 3].map(part => receipt(part, '外部错误：取消失败')), inbox)).toContain('投递失败')
  const text = [1, 2, 3].map(part => {
    const row = receipt(part)
    return { ...row, metadata: { ...row.metadata, planned_emoji: true } }
  })
  expect(render(text, inbox)).toContain('投递中（已送达 3/4，待确认 1）')
  const emoji = { ...receipt(4), metadata: { reply_id: 20, planned_emoji: true } }
  expect(render([emoji, ...text], inbox)).toContain('全部送达（已送达 4/4）')
  expect(render([receipt(3)], inbox)).toContain('回执不全')
  expect(render([receipt(1), receipt(1, '失败')], inbox)).toContain('回执不全')
  expect(render([{ ...receipt(1), metadata: {} }], inbox)).toContain('缺少回复编号')
  const recovery = { ...receipt(3, '进程中断'), metadata: { reply_id: 20, reconciled_after_restart: true, missing_segments: [3] } }
  expect(render([receipt(1), receipt(2), recovery], inbox)).toContain('部分送达（已送达 2/3，失败 1）')
})
