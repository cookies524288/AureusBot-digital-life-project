import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import type { PseudoCliSnapshot } from './monitor-data'
import { PseudoCliPanel } from './pseudo-cli-panel'

const snapshot: PseudoCliSnapshot = {
  mode: 'in_conversation', updated_at: '2026-12-08T12:00:00+08:00', active_scope: '测试群',
  layers: ['大厅', 'QQ', '测试群'],
  page_index: 0, has_older: true, has_newer: false, pending_newer_count: 0,
  title_bar: '当前界面', body_text: '来信正文', status_bar: '第 1 页',
  full_screen_text: '当前界面\n来信正文\n第 1 页', model_context_text: '真实上下文\n只出现一次',
  tools_by_category: { '发声与互动': [{ name: 'reply', brief: '回复会话' }],
    '窗口与翻页': [{ name: 'scroll_page', brief: '翻阅其他页面' }] },
  working_memory: { summary: '约定周五再聊', items: [{ record_id: 12, scope: '测试群', source: 'focus',
    why: '明确约定', content: '周五见面' }], activities: [{ timestamp: '2026-12-08T11:59:00+08:00',
    kind: 'navigation', summary: '进入测试群' }], monologues: ['先读最新消息。'] },
}

test('伪 CLI 原样显示最近一次实际入模上下文，不重复渲染快照装饰', () => {
  const markup = renderToStaticMarkup(<PseudoCliPanel snapshot={snapshot} />)
  expect(markup).not.toContain('瞬时记忆 · 当前视野')
  expect(markup).not.toContain(snapshot.full_screen_text)
  expect(markup).not.toContain('monitor-inspection')
  expect(markup).toContain('真实上下文\n只出现一次')
  expect(markup).not.toContain('scroll_page')
  expect(markup).not.toContain('周五见面')
  expect(markup.match(/真实上下文/g)).toHaveLength(1)
})

test('嵌入式终端顶部标签按当前所在层级渲染并高亮最后一层', () => {
  const groupMarkup = renderToStaticMarkup(<PseudoCliPanel snapshot={snapshot} />)
  expect(groupMarkup).toContain('大厅')
  expect(groupMarkup).toContain('QQ')
  expect(groupMarkup).toContain('测试群')
  expect(groupMarkup).toMatch(/<li[^>]*aria-current="location"[^>]*data-tooltip="测试群"/)
  expect(groupMarkup.match(/aria-current="location"/g)).toHaveLength(1)

  const platformMarkup = renderToStaticMarkup(<PseudoCliPanel snapshot={{ ...snapshot, mode: 'lobby', active_scope: null, layers: ['大厅', 'QQ'] }} />)
  expect(platformMarkup).toMatch(/<li[^>]*aria-current="location"[^>]*data-tooltip="QQ"/)

  const lobbyMarkup = renderToStaticMarkup(<PseudoCliPanel snapshot={{ ...snapshot, mode: 'lobby', active_scope: null, layers: ['大厅'] }} />)
  expect(lobbyMarkup).toMatch(/<li[^>]*aria-current="location"[^>]*data-tooltip="大厅"/)

  const idleMarkup = renderToStaticMarkup(<PseudoCliPanel snapshot={{ ...snapshot, mode: 'idle', active_scope: null, layers: [], model_context_text: '' }} />)
  expect(idleMarkup).toMatch(/<li[^>]*aria-current="location"[^>]*data-tooltip="待机"/)
})

test('已发出请求直接显示原文，保留层级和复制操作，清空时禁用复制', () => {
  const html = renderToStaticMarkup(<PseudoCliPanel snapshot={{ ...snapshot,
    request_source: '大厅 / 网页 / 会话甲 · 第 2 页', request_started_at: '2026-12-08T11:30:00+08:00',
    request_dispatched: true, request_status: 'failed' }} />)
  expect(html).toContain('测试群')
  expect(html).toContain('aria-label="复制上下文"')
  expect(html).toMatch(/role="region"[^>]*><pre>真实上下文\n只出现一次<\/pre>/)
  expect(html).not.toMatch(/最近发出的 Planner 请求|含私密内容|会话甲|来源|调用失败|<time|离线预览/)
  const cleared = renderToStaticMarkup(<PseudoCliPanel snapshot={{ ...snapshot, request_dispatched: false, model_context_text: '' }} />)
  expect(cleared).not.toMatch(/真实上下文|离线预览/)
  expect(cleared).toContain('暂无可显示的已发出请求')
  expect(cleared).toMatch(/<button(?=[^>]*aria-label="复制上下文")[^>]*disabled/)
})

test('图片按派发顺序提供键盘入口，先展示纯文本，不提前加载图片', () => {
  const html = renderToStaticMarkup(<PseudoCliPanel snapshot={{ ...snapshot,
    model_context_text: '【system】\n身份原文\n【user】\n<script>合成私聊</script>\n图甲\n图乙',
    request_images: ['图甲', '图乙'].map((label, index) => ({
      label, position: index + 1, image_ref: 'synthetic-' + index, mime: 'image/png',
    })),
  }} />)
  expect(html).toContain('身份原文\n【user】\n&lt;script&gt;合成私聊&lt;/script&gt;')
  const summaries = [...html.matchAll(/<summary[^>]*>(.*?)<\/summary>/g)]
  expect(summaries.map(([, label]) => label.replace(/<[^>]+>/g, ''))).toEqual(['查看图片 1图甲', '查看图片 2图乙'])
  expect(html).not.toMatch(/<img|synthetic-|<script>/)
})

test('画质、实际尺寸和顺序可在展开前阅读，预览不显示派发结果和图片入口', () => {
  const issued: PseudoCliSnapshot = { ...snapshot, request_dispatched: true, request_status: 'cancelled',
    request_images: [
      { position: 1, label: '甲'.repeat(80) + '末尾', tier: 'thumbnail', width: 160, height: 80, mime: 'image/png', image_ref: 'hidden-thumb' },
      { position: 2, label: '图乙', tier: 'high', width: 320, height: 256, mime: 'image/png', image_ref: 'hidden-high' },
    ],
  }
  const html = renderToStaticMarkup(<PseudoCliPanel snapshot={issued} />)
  const labels = [...html.matchAll(/<summary[^>]*>(.*?)<\/summary>/g)].map(([, label]) => label.replace(/<[^>]+>/g, ''))
  expect(labels).toEqual(['查看图片 1缩略图160 × 80 像素' + '甲'.repeat(80) + '末尾', '查看图片 2高清320 × 256 像素图乙'])
  expect(html).not.toMatch(/<img|hidden-thumb|hidden-high|已完成|已取消/)
  const preview = renderToStaticMarkup(<PseudoCliPanel snapshot={{ ...issued,
    request_dispatched: false, request_status: 'completed' }} />)
  expect(preview).toContain('>离线预览</span>')
  expect(preview).toContain(snapshot.model_context_text)
  expect(preview).not.toMatch(/已完成|最近发出的 Planner 请求|查看图片/)
  const textOnly = renderToStaticMarkup(<PseudoCliPanel snapshot={{ ...issued, request_images: [] }} />)
  expect(textOnly).not.toContain('查看图片')
})

test('请求中存在召回记录时仍只显示原文', () => {
  const issued: PseudoCliSnapshot = { ...snapshot, recall_dispatches: [
    { task: 'plan', sources: ['a00000000001', 'b00000000002'], natural: ['a00000000001'], explicit: ['b00000000002'] },
    { task: 'reply', sources: ['a00000000001'], natural: ['a00000000001'], explicit: [] },
  ] }
  const html = renderToStaticMarkup(<PseudoCliPanel snapshot={issued} />)
  expect(html).toContain(snapshot.model_context_text)
  expect(html).not.toMatch(/本轮记忆来源|规划器|回复器|自动召回|主动查询|a00000000001|b00000000002/)
  const denied = renderToStaticMarkup(<PseudoCliPanel snapshot={{ ...issued, model_context_text: '' }} />)
  expect(denied).not.toContain('a00000000001')
  expect(denied).not.toContain('本轮记忆来源')
})
