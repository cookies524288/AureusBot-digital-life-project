import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import type { LiveMemory, PseudoCliSnapshot } from './monitor-data'
import { MemoryLayers } from './memory-panel'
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
  expect(markup).toContain('瞬时记忆 · 当前视野')
  expect(markup).toContain(snapshot.full_screen_text)
  expect(markup).toContain('真实上下文\n只出现一次')
  expect(markup).not.toContain('scroll_page')
  expect(markup).not.toContain('周五见面')
  expect(markup.match(/真实上下文/g)).toHaveLength(1)
})

const seen = '2026-12-08T12:00:00+08:00'
const member = { kind: 'qzone_post', text: '现场观察', status: 'observed', attribution: '合成甲', source_label: 'QQ 空间',
  observed_at: seen, occurred_at: '2026-12-05T05:30:00+08:00', timeline_id: 23, reason: '新帖' }
const live: LiveMemory = {
  ...snapshot.working_memory,
  short_term: { as_of: seen, capacity: 5, retain: 2, pending_groups: 9, visible_groups: 5, source_count: 10,
    groups: [{ key: 'first', protected: true, members: [member, { ...member, kind: 'comment', text: '尝试回复',
      attribution: '合成乙', status: 'unconfirmed', timeline_id: null }] }],
    activities: [{ timestamp: seen, kind: 'monologue', summary: '想去看看' }], has_older: false, next_before: null },
  mid_term: { state: 'ready', rolling_text: '本周约好见面', updated_at: seen, source_count: 2, reflection_text: '独立反思' },
  index_available: false,
}

test('四层观察保留分组顺序、来源、保护与确认状态，只渲染一次新格式', () => {
  const html = renderToStaticMarkup(<MemoryLayers memory={live} />)
  for (const label of ['短期记忆 · 近期经历', '5 / 5 组', '共待整理 9 组', '10 条原件', '保护中',
    '已看到', '发布于', '看到于', '未确认', '近期活动', '仅有意向', '中期记忆 · 滚动摘要', '本周约好见面',
    '自主反思', '长期记忆索引当前不可用', '/memory/text', '/memory/profiles']) expect(html).toContain(label)
  expect(html.indexOf('合成甲')).toBeLessThan(html.indexOf('合成乙'))
  expect(html.match(/查看时间线原件/g)).toHaveLength(1)
  expect(html).toContain('/timeline?record=23')
  expect(html.match(/独立反思/g)).toHaveLength(1)
  expect(html).not.toContain('周五见面')
  expect(html).not.toContain('约定周五再聊')
  const legacy = renderToStaticMarkup(<MemoryLayers memory={snapshot.working_memory} />)
  expect(legacy).toContain('周五见面')
  expect(legacy).toContain('约定周五再聊')
})

test.each([
  ['empty', '尚未生成摘要'], ['pending', '等待整理'], ['stale', '等待重建'],
  ['cleared', '已清空'], ['error', '整理失败'], ['ready', '已整理'],
] as const)('中期摘要状态 %s 独立于反思和旧摘要文本', (state, label) => {
  const html = renderToStaticMarkup(<MemoryLayers memory={{ ...live, mid_term: {
    state, rolling_text: '', reflection_text: '', updated_at: null, source_count: 0,
  } }} />)
  expect(html).toContain(label)
  expect(html).not.toContain('自主反思')
  expect(html).not.toContain('约定周五再聊')
})

test('嵌入式终端顶部标签按当前所在层级渲染并高亮最后一层', () => {
  const groupMarkup = renderToStaticMarkup(<PseudoCliPanel snapshot={snapshot} />)
  expect(groupMarkup).toContain('大厅')
  expect(groupMarkup).toContain('QQ')
  expect(groupMarkup).toContain('测试群')
  expect(groupMarkup).toMatch(/<li[^>]*data-active="true"[^>]*aria-current="location"[^>]*title="测试群"/)
  expect(groupMarkup.match(/data-active="true"/g)).toHaveLength(1)

  const platformMarkup = renderToStaticMarkup(<PseudoCliPanel snapshot={{ ...snapshot, mode: 'lobby', active_scope: null, layers: ['大厅', 'QQ'] }} />)
  expect(platformMarkup).toMatch(/<li[^>]*data-active="true"[^>]*aria-current="location"[^>]*title="QQ"/)

  const lobbyMarkup = renderToStaticMarkup(<PseudoCliPanel snapshot={{ ...snapshot, mode: 'lobby', active_scope: null, layers: ['大厅'] }} />)
  expect(lobbyMarkup).toMatch(/<li[^>]*data-active="true"[^>]*aria-current="location"[^>]*title="大厅"/)

  const idleMarkup = renderToStaticMarkup(<PseudoCliPanel snapshot={{ ...snapshot, mode: 'idle', active_scope: null, layers: [], model_context_text: '' }} />)
  expect(idleMarkup).toMatch(/<li[^>]*data-active="true"[^>]*aria-current="location"[^>]*title="待机"/)
})

test('当前视野和已发出请求的来源、时间及结果独立显示', () => {
  const html = renderToStaticMarkup(<PseudoCliPanel snapshot={{ ...snapshot,
    request_source: '大厅 / 网页 / 会话甲 · 第 2 页', request_started_at: '2026-12-08T11:30:00+08:00',
    request_status: 'failed' }} />)
  expect(html).toContain('测试群')
  expect(html).toContain('最近发出的 Planner 请求')
  expect(html).not.toContain('已脱敏')
  expect(html).toContain('仅供已登录的维护者查看')
  expect(html).toContain('大厅 / 网页 / 会话甲 · 第 2 页 · 调用失败')
  expect(html).toContain('2026-12-08T11:30:00+08:00')
  expect(html).toContain(snapshot.updated_at)
  expect(html).not.toContain('实际收到')
  const cleared = renderToStaticMarkup(<PseudoCliPanel snapshot={{ ...snapshot, model_context_text: '' }} />)
  expect(cleared).not.toContain('真实上下文')
  expect(cleared).toContain('暂无可显示的已发出请求')
})

test('图片按派发顺序提供键盘入口，先展示纯文本，不提前加载图片', () => {
  const html = renderToStaticMarkup(<PseudoCliPanel snapshot={{ ...snapshot,
    model_context_text: '【system】\n身份原文\n【user】\n<script>合成私聊</script>\n图甲\n图乙',
    request_images: ['图甲', '图乙'].map((label, index) => ({
      label, position: index + 1, image_ref: 'synthetic-' + index, mime: 'image/png',
    })),
  }} />)
  expect(html).toContain('身份原文\n【user】\n&lt;script&gt;合成私聊&lt;/script&gt;')
  expect(html.indexOf('查看图片 1 · 图甲')).toBeGreaterThan(0)
  expect(html.indexOf('查看图片 2 · 图乙')).toBeGreaterThan(html.indexOf('查看图片 1 · 图甲'))
  expect(html).not.toMatch(/<img|synthetic-|<script>/)
})
