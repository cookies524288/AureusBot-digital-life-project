import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { ImpulsePanel } from './impulse-panel'

test('自主活动展示念头热情度及最近一次仲裁的时间和原因', () => {
  const decidedAt = '2026-12-07T18:00:00+08:00'
  const dueAt = '2026-12-08T18:00:00+08:00'
  const markup = renderToStaticMarkup(<ImpulsePanel thoughts={[
    { id: 1, title: '流星的来由', kind: 'curiosity', passion: 0.72, due_at: dueAt },
  ]} last_impulse={{ kind: 'thought', label: '推进念头', score: 0.72,
    runner_up_kind: 'reminisce', decided_at: decidedAt, reason: '对这件事仍有兴致' }} />)
  expect(markup).toContain('念头')
  expect(markup).not.toContain('想查查')
  expect(markup).toContain('aria-label="热情度 流星的来由" aria-valuenow="72"')
  expect(markup).toContain(`dateTime="${dueAt}"`)
  expect(markup).toContain('最近一次自主冲动')
  expect(markup).toContain('推进念头')
  expect(markup).toContain(`dateTime="${decidedAt}"`)
  expect(markup).toContain('对这件事仍有兴致')
})

test('同类念头省略重复徽标，混合列表逐条标明类别', () => {
  const first = { id: 1, title: '整理书架', kind: 'personal', passion: 0.4, due_at: null } as const
  const second = { ...first, id: 2, title: '查阅书目' }
  const uniform = renderToStaticMarkup(<ImpulsePanel thoughts={[first, second]} />)
  expect(uniform).not.toContain('个人念头')
  expect(uniform).toMatch(/整理书架.*40%.*查阅书目.*40%/)
  const mixed = renderToStaticMarkup(<ImpulsePanel thoughts={[first, { ...second, kind: 'curiosity' }]} />)
  expect(mixed).toMatch(/整理书架.*个人念头.*查阅书目.*想查查/)
})

test('没有念头或仲裁记录时隐藏自主活动卡片', () => {
  expect(renderToStaticMarkup(<ImpulsePanel thoughts={[]} last_impulse={null} />)).toBe('')
})
