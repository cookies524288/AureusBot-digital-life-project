import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { ImpulsePanel } from './impulse-panel'

test('自主活动展示未完念头热情度及最近一次仲裁的时间和原因', () => {
  const decidedAt = '2026-12-07T18:00:00+08:00'
  const dueAt = '2026-12-08T18:00:00+08:00'
  const markup = renderToStaticMarkup(<ImpulsePanel open_loops={[
    { id: 1, title: '流星的来由', kind: 'curiosity', passion: 0.72, due_at: dueAt },
  ]} last_impulse={{ kind: 'open_loop', label: '推进未完念头', score: 0.72,
    runner_up_kind: 'reminisce', decided_at: decidedAt, reason: '对这件事仍有兴致' }} />)
  expect(markup).toContain('正在惦记的事')
  expect(markup).toContain('想查查')
  expect(markup).toContain('aria-label="热情度 · 流星的来由" aria-valuenow="72"')
  expect(markup).toContain(`dateTime="${dueAt}"`)
  expect(markup).toContain('最近一次自主冲动')
  expect(markup).toContain('推进未完念头')
  expect(markup).toContain(`dateTime="${decidedAt}"`)
  expect(markup).toContain('对这件事仍有兴致')
})

test('没有未完念头或仲裁记录时隐藏自主活动卡片', () => {
  expect(renderToStaticMarkup(<ImpulsePanel open_loops={[]} last_impulse={null} />)).toBe('')
})
