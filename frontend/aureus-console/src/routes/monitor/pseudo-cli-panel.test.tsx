import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import type { PseudoCliSnapshot } from './monitor-data'
import { PseudoCliPanel } from './pseudo-cli-panel'

const snapshot: PseudoCliSnapshot = {
  mode: 'in_conversation', updated_at: '2026-12-08T12:00:00+08:00', active_scope: '测试群',
  page_index: 0, has_older: true, has_newer: false, pending_newer_count: 0,
  title_bar: '当前界面', body_text: '来信正文', status_bar: '第 1 页',
  full_screen_text: '当前界面\n来信正文\n第 1 页',
  tools_by_category: { '发声与互动': [{ name: 'reply', brief: '回复会话' }],
    '窗口与翻页': [{ name: 'scroll_page', brief: '翻阅其他页面' }] },
  working_memory: { summary: '约定周五再聊', items: [{ record_id: 12, scope: '测试群', source: 'focus',
    why: '明确约定', content: '周五见面' }], activities: [{ timestamp: '2026-12-08T11:59:00+08:00',
    kind: 'navigation', summary: '进入测试群' }], monologues: ['先读最新消息。'] },
}

test('伪 CLI 直接显示完整屏幕、分类工具和精选记忆轨迹', () => {
  const markup = renderToStaticMarkup(<PseudoCliPanel snapshot={snapshot} />)
  expect(markup).toContain('当前界面\n来信正文\n第 1 页')
  expect(markup).toContain('发声与互动')
  expect(markup).toContain('scroll_page')
  expect(markup).toContain('周五见面')
  expect(markup).toContain('明确约定')
  expect(markup).toContain('进入测试群')
  expect(markup).toContain('先读最新消息。')
})
