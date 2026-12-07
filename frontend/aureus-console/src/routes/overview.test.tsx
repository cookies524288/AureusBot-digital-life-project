import { readFileSync } from 'node:fs'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { StatusEmitter } from './overview-motion'
import { PlannerUiPanel } from './planner-ui-panel'

const overviewStyles = readFileSync(new URL('./overview.css', import.meta.url), 'utf8')

test('总览星盘接入环境动效与材质包', () => {
  expect(renderToStaticMarkup(<StatusEmitter state="idle" />)).toContain('data-motion-slot="ambient-orbit"')
  for (const slot of ['star', 'wave', 'ring']) expect(overviewStyles).toContain(`var(--mat-overview-${slot}-color)`)
  expect(overviewStyles).not.toContain('@keyframes')
})

test('总览显示大厅、聊天窗口及空闲状态和完整未读数', () => {
  const idle = { mode: 'idle', platform: null, kind: null, conversation_name: null, unread_total: 0 } as const
  const idleMarkup = renderToStaticMarkup(<PlannerUiPanel state={idle} />)
  expect(idleMarkup).toContain('空闲')
  expect(idleMarkup).toContain('全局未读 0 条')

  const lobbyMarkup = renderToStaticMarkup(<PlannerUiPanel state={{ ...idle, mode: 'lobby', unread_total: 126 }} />)
  expect(lobbyMarkup).toContain('在大厅浏览')
  expect(lobbyMarkup).toContain('全局未读 126 条')
  expect(lobbyMarkup).toContain('data-tone="danger"')

  const chatMarkup = renderToStaticMarkup(<PlannerUiPanel state={{
    ...idle, mode: 'in_conversation', platform: 'qq', kind: 'group', conversation_name: '合成群聊',
  }} />)
  expect(chatMarkup).toContain('在「合成群聊」窗口中')
  expect(chatMarkup).toContain('QQ · 群聊')
})
