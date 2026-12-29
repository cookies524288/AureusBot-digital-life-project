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
  expect(first).toMatch(/等待投递回执.*投递中.*已送达.*1\/3.*待确认.*<dd>2<\/dd>/)
  expect(first).not.toContain('没有调用记录')
  const partial = [receipt(3, '拒绝'), receipt(2), receipt(1), receipt(1)]
  const html = render([...partial, receipt(1, '', 30)], inbox)
  expect(html).toMatch(/部分送达.*<dd>#20<\/dd>.*已送达.*2\/3.*失败.*<dd>1<\/dd>/)
  expect(html).toMatch(/投递中.*<dd>#30<\/dd>.*已送达.*1\/3.*待确认.*<dd>2<\/dd>/)
  expect(html).not.toContain('未送达')
  const done = render([receipt(3), receipt(1), receipt(2)], inbox)
  expect(done).toMatch(/文字已送达.*ui-stage-status">3\/3<.*没有调用记录.*文字分段全部送达/)
  for (const part of [1, 2, 3]) expect(done).toContain(`<dt>第 ${part} 段</dt><dd>已送达</dd>`)
  expect(render([1, 2, 3].map(part => receipt(part, '失败')), inbox)).toContain('投递失败')
  expect(render([1, 2, 3].map(part => receipt(part, '第 ' + part + '/3 段：还在等待的回复分段已取消，未投递。')), inbox)).toContain('已取消')
  expect(render([1, 2, 3].map(part => receipt(part, '外部错误：取消失败')), inbox)).toContain('投递失败')
  const text = [1, 2, 3].map(part => {
    const row = receipt(part)
    return { ...row, metadata: { ...row.metadata, planned_emoji: true } }
  })
  expect(render(text, inbox)).toMatch(/投递中.*已送达.*3\/4.*待确认.*<dd>1<\/dd>/)
  const emoji = { ...receipt(4), metadata: { reply_id: 20, planned_emoji: true } }
  expect(render([emoji, ...text], inbox)).toMatch(/全部送达.*ui-stage-status">4\/4</)
  expect(render([receipt(3)], inbox)).toContain('回执不全')
  expect(render([receipt(3)], inbox)).not.toContain('没有调用记录')
  expect(render([receipt(1), receipt(1, '失败')], inbox)).toContain('回执不全')
  expect(render([{ ...receipt(1), metadata: {} }], inbox)).toContain('缺少回复编号')
  const recovery = { ...receipt(3, '进程中断'), metadata: { reply_id: 20, reconciled_after_restart: true, missing_segments: [3] } }
  expect(render([receipt(1), receipt(2), recovery], inbox)).toMatch(/部分送达.*2\/3.*失败.*<dd>1<\/dd>.*重启核对.*进程中断/)
})

test('总览和收件箱使用同一投递结论，仅收件箱保留分段详情', () => {
  const mixed = [receipt(1), receipt(2), receipt(3, '第三段超时')]
  const overview = renderToStaticMarkup(<RoundFlow compact records={mixed} live={null} />)
  const inbox = render(mixed, true)
  expect(overview).toContain('部分送达')
  expect(overview).toContain('轮次 #10')
  expect(overview).not.toMatch(/ui-stage-row|第三段超时|2\/3|没有调用记录/)
  expect(inbox).toMatch(/部分送达.*ui-stage-label.*投递.*第三段超时.*第 1 段.*第 2 段.*第 3 段/)
  expect(inbox).toContain(render(mixed, false))
  expect(render([...mixed, receipt(1, '', 30), receipt(2, '', 30), receipt(3, '', 30)], true))
    .toMatch(/部分送达.*#20.*#30/)
})

function plan(metadata: TimelineRecord['metadata']): TimelineRecord {
  return { ...receipt(1), id: 11, event_type: 'reply_reference', content: '建议回复', metadata }
}

test('总览按调用顺序显示去重的模型名，仅显示单次耗时和整轮计时', () => {
  const history = plan({
    organ_calls: [
      { organ: 'judge', duration_ms: 0 },
      { organ: 'planner', model: '  ', duration_ms: 35, status: 'failed', reason: '调用异常' },
      { organ: 'text_embedding', model: '[甲] 文本', duration_ms: 200 },
      { organ: 'image_embedding', model: '乙/图片', duration_ms: 300 },
      { organ: 'text_embedding', model: '丙/文本', duration_ms: 400 },
      { organ: 'replyer', model: '[甲] 乙/正文' },
    ],
    stage_timings: { planner_ms: 35 }, image_recall: { status: 'waiting' },
    total_first_token_ms: 1111, total_end_to_end_ms: 2222,
  })
  const background = { ...history, id: 12, event_type: 'background_images',
    metadata: { background_images: { status: 'completed', image_count: 1 } } }
  const html = renderToStaticMarkup(<RoundFlow compact records={[history, background]} live={null} />)
  expect([...html.matchAll(/class="ui-stage-label">([^<]+)</g)].map(match => match[1]))
    .toEqual(['判断', '规划', '向量召回 文本、图片', '生成回复 正文'])
  expect([...html.matchAll(/class="ui-stage-duration">([^<]+)</g)].map(match => match[1]))
    .toEqual(['0 秒', '&lt;0.1 秒'])
  expect(html).toMatch(/首字用时.*1\.11 秒.*收件至首次送达.*2\.22 秒/)
  expect(html).not.toMatch(/<details|ui-stage-status|ui-stage-reason|调用异常|阶段计时|图片记忆|后台图片描述/)
})

test('总览规划按顺序保留多次行动，去掉重复来源和已被否决的工具结果', () => {
  const history = plan({
    actions: [
      { action: 'query_memory', status: 'requested', reason: '内部依据' },
      { action: 'query_memory', status: 'completed', query: '内部查询' },
      { action: 'query_meme', status: 'success' },
      { action: 'query_memory', status: 'succeeded' },
      { action: 'reply', status: 'rejected', reference: '内部引用' },
      { action: 'qq_poke', status: 'requested' },
    ],
    planner_tools: ['query_memory', 'query_meme', 'query_memory', 'reply', 'qq_poke']
      .map(action => ({ action, status: 'completed', reason: '内部工具结果' })),
  })
  const html = renderToStaticMarkup(<RoundFlow compact records={[history]} live={null}
    replyMonologues={[{ plan_id: 9, content: '另一轮独白' }, { plan_id: 11, content: '历史独白' }]} />)
  expect(html.match(/<details/g)).toHaveLength(1)
  expect(html).toMatch(/ui-stage-label">规划<.*<dt>内心独白<\/dt>.*历史独白.*<dt>行动/)
  expect([...html.matchAll(/<dt>行动<\/dt><dd>([^<]+)</g)].map(match => match[1]))
    .toEqual(['查询记忆', '查询梗百科', '查询记忆', '戳一戳'])
  expect(html).not.toMatch(/另一轮独白|内部|建议回复|选择回复|已请求|已拒绝/)
})

test('只有未成功的行动或空白独白时规划不能展开，单独的工具完成记录可以展开', () => {
  const actions = ['requested', 'running', 'failed', 'rejected', 'cancelled', 'not_run']
    .map(status => ({ action: 'query_memory', status }))
  const empty = renderToStaticMarkup(<RoundFlow compact records={[plan({ actions })]} live={null}
    replyMonologues={[{ plan_id: 11, content: '   ' }]} />)
  expect(empty).toContain('ui-stage-label">规划<')
  expect(empty).not.toMatch(/<details|内心独白|<dt>行动|ui-stage-label">查询记忆/)
  const tools = renderToStaticMarkup(<RoundFlow compact records={[]} live={{
    id: 10, started_at: null, conversation: null, stage_timings: {}, total_first_token_ms: null,
    calls: [], suggestion: null,
    tools: [{ action: 'query_memory', status: 'completed', reason: '内部查询', duration_ms: 42 }],
  }} />)
  expect(tools).toMatch(/<details.*ui-stage-label">规划<.*<dt>行动<\/dt><dd>查询记忆<\/dd>/)
  expect(tools).not.toMatch(/内部查询|ui-stage-duration|内心独白/)
})

test('实时规划只有授权独白时也能展开，不展示未采用的独白或建议内容', () => {
  const renderPlan = (should_reply: boolean) => renderToStaticMarkup(<RoundFlow compact records={[]} live={{
    id: 10, started_at: null, conversation: null, stage_timings: {}, total_first_token_ms: null,
    calls: [{ organ: 'planner', label: '规划', model: '甲/规划模型', status: 'completed', duration_ms: 1200, reason: '' }],
    tools: [], suggestion: { should_reply, monologue: '实时独白', intent: '内部意图', reason: '内部依据', length: null },
  }} />)
  const authorized = renderPlan(true)
  expect(authorized).toMatch(/<details.*规划 规划模型.*1\.2 秒.*<dt>内心独白<\/dt>.*实时独白/)
  expect(authorized).not.toMatch(/内部|<dt>行动/)
  expect(renderPlan(false)).not.toMatch(/<details|实时独白|内部/)
})
