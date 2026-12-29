import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { SubagentStatusPanel } from './subagent-status-panel'
import { plannerAction } from './timeline-item'

test('有后台任务时显示计数、终态、耗时和工具调用次数', () => {
  const time = '2026-12-07T18:00:00+08:00'
  const common = { started_at: time, duration_ms: 1800, tool_calls: 2, rounds: 1 }
  const html = renderToStaticMarkup(<SubagentStatusPanel subagents={{
    active_count: 1,
    recent: [
      { ...common, task_id: 'test-active', status: 'running', finished_at: null },
      { ...common, task_id: 'test-done', status: 'completed', finished_at: time },
    ],
  }} />)
  expect(html).toContain('后台子代理')
  expect(html).toContain('运行中 1 项')
  expect(html).toContain('已完成')
  expect(html).toMatch(/>1\.80 秒<\/p>.*>2 次工具调用<\/p>.*>1 轮<\/p>/)
  expect(html).not.toContain('test-active')
})

test('只有已结束的后台任务时保留任务和结果，隐藏零计数', () => {
  const time = '2026-12-07T18:00:00+08:00'
  const html = renderToStaticMarkup(<SubagentStatusPanel subagents={{ active_count: 0,
    recent: [{ task_id: 'ended', started_at: time, finished_at: time, duration_ms: 0,
      tool_calls: 0, rounds: 1, status: 'failed' }],
  }} />)
  expect(html).toContain('后台子代理')
  expect(html).toContain('失败')
  expect(html).not.toContain('运行中')
})

test('没有后台子代理任务时隐藏卡片', () => {
  expect(renderToStaticMarkup(<SubagentStatusPanel subagents={{ active_count: 0, recent: [] }} />)).toBe('')
})

test('总览轮次流程和时间线共用后台子代理工具标题', () => {
  expect(plannerAction('subagent_status')).toBe('查看子代理状态')
  expect(plannerAction('subagent_cancel')).toBe('终止子代理')
})
