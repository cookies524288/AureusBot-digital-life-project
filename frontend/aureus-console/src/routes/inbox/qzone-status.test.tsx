import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, test, vi } from 'vitest'

import { createConsoleQueryClient } from '../../lib/query'
import { configFields, nestedChanges, parseConfigValue } from '../config/config-data'
import { qzoneStatusOptions, QzoneStatusPanel } from './qzone-status'

afterEach(() => vi.unstubAllGlobals())

test('从 QQ 空间状态 API 读取回执并渲染为只读资料', async () => {
  const fetch = vi.fn().mockResolvedValue(Response.json({
    enabled: true, connected: false, browse_cooldown_seconds: 1800,
    post_enabled: true, comment_enabled: false,
    feeds: [
      { feed_id: 'test-feed', author_name: '合成好友', content: '<b>合成动态</b>',
        published_at: '2026-12-01T10:05:00Z', first_seen_at: '2026-12-02T12:15:00Z' },
      { feed_id: 'legacy-feed', author_name: '合成好友', content: '缺少发布时间',
        published_at: null, first_seen_at: '2026-11-20T05:59:00Z' },
    ],
    actions: [{ action_kind: 'like', detail: '平台未确认空间点赞操作成功。', recorded_at: '2026-12-02T13:35:00Z' }],
  }))
  vi.stubGlobal('fetch', fetch)
  const client = createConsoleQueryClient()
  try {
    const status = await client.fetchQuery(qzoneStatusOptions)
    expect(fetch).toHaveBeenCalledWith('/api/qzone/status', expect.objectContaining({ signal: expect.any(AbortSignal) }))
    const markup = renderToStaticMarkup(<QzoneStatusPanel status={status} />)
    expect(markup).toContain('等待 QQ 连接')
    const unavailable = renderToStaticMarkup(<QzoneStatusPanel status={{ ...status, available: false }} />)
    expect(unavailable).toContain('暂时无法获取 QQ 空间实时状态')
    expect(unavailable).not.toContain('等待 QQ 连接')
    expect(unavailable).not.toContain('合成好友')
    expect(markup).toContain('浏览最短间隔</dt><dd>1800 秒')
    expect(markup).toContain('发布和删除自己的说说</dt><dd>已开启')
    expect(markup).toContain('评论和回复</dt><dd>已关闭')
    expect(markup).not.toContain('批准')
    expect(markup).toContain('发布时间</dt><dd><time dateTime="2026-12-01T10:05:00Z">2026年')
    expect(markup).toContain('首次看到</dt><dd><time dateTime="2026-12-02T12:15:00Z">')
    expect(markup).toContain('发布时间</dt><dd>未知')
    expect(markup).toContain('<time dateTime="2026-12-02T13:35:00Z">')
    expect(markup).toContain('合成好友')
    expect(markup).toContain('&lt;b&gt;合成动态&lt;/b&gt;')
    expect(markup).toContain('平台未确认空间点赞操作成功。')
    expect(markup).not.toContain('<button')
  } finally {
    client.clear()
  }
})

test('QQ 空间设置生成可保存的嵌套白名单和开关', () => {
  const fields = configFields({ exists: false, biochemical_sources: {}, chat_meme_glossary_count: 0, config: {}, readonly: [], no_default: [], password_sections: [], schema: {
    properties: { qzone: { $ref: '#/$defs/QzoneConfig' } },
    $defs: { QzoneConfig: { properties: {
      enabled: { type: 'boolean', default: false, 'x-aureus-meta': { title: '启用 QQ 空间', hint: '', tab: 'qzone' } },
      allowed_friend_account_ids: { type: 'array', default: [],
        'x-aureus-meta': { title: '空间好友账号白名单', hint: '', tab: 'qzone' } },
    } } },
  } }, false, true)
  const enabled = fields.find(field => field.key === 'qzone.enabled')!
  const whitelist = fields.find(field => field.key === 'qzone.allowed_friend_account_ids')!
  expect(whitelist).toMatchObject({ tab: 'qzone', group: '' })
  expect(parseConfigValue(whitelist, '{}').error).toBeDefined()
  expect(nestedChanges({
    [enabled.key]: parseConfigValue(enabled, true).value,
    [whitelist.key]: parseConfigValue(whitelist, '["20000"]').value,
  })).toEqual({ qzone: { enabled: true, allowed_friend_account_ids: ['20000'] } })
})

test('仅展示查询时有依据的额度和等待，禁用时不声称动作可用', () => {
  const item = { enabled: true, daily_limit: 1, remaining: 0, interval_seconds: 600, wait_seconds: 300, reason: '今日额度已用完' }
  const state = { checked_at: '2026-12-02T13:35:00Z', enabled: true, connected: true, post_enabled: true,
    comment_enabled: true, browse_cooldown_seconds: 0, actions: [], feeds: [],
    limits: { browse: item, like: item, comment: item, post: item,
      delete: { ...item, daily_limit: -1, interval_seconds: 60, reason: '查询时还需等 30 秒' } } }
  const markup = renderToStaticMarkup(<QzoneStatusPanel status={state} />)
  expect(markup).toContain('今日额度已用完')
  expect(markup).toContain('查询时还需等 30 秒')
  expect(markup).toContain('每日不限')
  const disabled = renderToStaticMarkup(<QzoneStatusPanel status={{ ...state, enabled: false }} />)
  expect(disabled.match(/未启用/g)).toHaveLength(1)
  expect(disabled).not.toMatch(/空间服务已关闭|查询时状态|查询时还需等 30 秒/)
  const offline = renderToStaticMarkup(<QzoneStatusPanel status={{ ...state, connected: false }} />)
  expect(offline.match(/等待 QQ 连接/g)).toHaveLength(1)
  expect(offline).not.toMatch(/QQ 未连接|查询时状态|今日额度已用完/)
  expect(offline).toContain('每日不限')
  expect(offline).toContain('许可已开启')
})
