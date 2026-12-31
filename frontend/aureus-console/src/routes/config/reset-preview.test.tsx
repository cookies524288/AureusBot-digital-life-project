import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { ResetPreview, type ResetReview } from './reset-preview'
import { CapacityReview } from './memo-capacity'
import type { ConfigData } from './config-data'

const data: ConfigData = {
  biochemical_sources: {}, chat_meme_glossary_count: 0,
  exists: true, readonly: [], no_default: [], password_sections: ['safety'], config: {},
  retention_warnings: { 'snapshots.max_total_megabytes': '启动时永久删除旧 ZIP，保留最新一份。' },
  schema: { properties: {
    heartbeat: { properties: { memos_max_items: { type: 'integer', 'x-aureus-meta': { tab: 'heartbeat', title: '备忘录上限', hint: '', effect: 'live' } } } },
    safety: { properties: { monthly_token_limit: { type: 'integer', 'x-aureus-meta': { tab: 'safety', title: '每月用量', hint: '' } } } },
    qzone: { properties: { allowed_friend_account_ids: { type: 'array', 'x-aureus-meta': { tab: 'qq', title: '好友范围', hint: '', effect: 'live' } } } },
    snapshots: { properties: { max_total_megabytes: { type: 'integer', 'x-aureus-meta': { tab: 'snapshots', title: '快照清理目标', hint: '' } } } },
  } },
}

const capacity = {
  active_limit: 25, saved_limit: 24, target_limit: 20, count: 21, snapshot: 'capacity-snapshot',
  candidates: [{ id: 3, revision: 2, content: '需要核对的第一条和第二行\n第二行',
    created_at: '2026-12-23T11:00:00Z', updated_at: '2026-12-23T12:30:00Z' }],
}

test('批量恢复的清单包括每条正文、编号和最后修改时间', () => {
  const review: ResetReview = { scope: { protected: true }, title: '预览受保护设置', snapshot: 'settings-snapshot',
    memo_capacity: capacity, changes: [{ key: 'heartbeat.memos_max_items', before: 24, after: 20, running: 25 }] }
  const markup = renderToStaticMarkup(<ResetPreview data={data} review={review} pending={false} error=""
    drafts={[]} onConfirm={() => { throw Error('unexpected write') }} onCancel={() => undefined} />)
  for (const phrase of ['备忘录上限 25 → 20 条', '文件已保存 24 条', '恢复后立即生效',
    '现有</dt><dd>21 条', '保留</dt><dd>20 条', '永久删除</dt><dd>1 条', '#3', capacity.candidates[0].content, capacity.candidates[0].updated_at,
    '当前网页密码']) expect(markup).toContain(phrase)
})

test('降低上限但无超额条目时明确显示删除零条', () => {
  const markup = renderToStaticMarkup(<CapacityReview preview={{ ...capacity, count: 3, candidates: [] }} />)
  expect(markup).toMatch(/现有<\/dt><dd>3 条.*保留<\/dt><dd>3 条.*永久删除<\/dt><dd>0 条/)
  expect(markup).not.toContain('无法恢复')
})

test('J02 受保护预览同时列出实际后果、两份草稿和生效时间，不自动提交', () => {
  const review: ResetReview = { scope: { protected: true }, title: '预览受保护设置', snapshot: 'synthetic', changes: [
    { key: 'snapshots.max_total_megabytes', before: 4096, after: 1024, running: 4096 },
    { key: 'safety.monthly_token_limit', before: 500, after: null, running: null },
    { key: 'qzone.allowed_friend_account_ids', before: ['100123'], after: [], running: ['100123'] },
  ] }
  const markup = renderToStaticMarkup(<ResetPreview data={data} review={review} pending={false} error=""
    drafts={[['全站设置', { 'snapshots.max_total_megabytes': '300' }], ['QQ 设置', { 'qzone.allowed_friend_account_ids': '100456' }]]}
    onConfirm={() => { throw Error('unexpected write') }} onCancel={() => undefined} />)
  for (const consequence of ['4096 → 1024', '重启后生效', '启动时永久删除', '恢复后与当前运行值一致', '恢复后立即生效',
    '不限制每月用量', '100123', '不限制可互动的好友', '全站设置未保存', 'QQ 设置未保存', '100456', '当前网页密码']) {
    expect(markup).toContain(consequence)
  }
})

test('高画质重置预览区分保存值与本次按总上限生效的值', () => {
  const vision = { properties: {
    max_images_per_request: { type: 'integer', default: 6, 'x-aureus-meta': { tab: 'vision', title: '单次附图上限', hint: '' } },
    high_detail_images_per_request: { type: 'integer', default: 3, 'x-aureus-meta': { tab: 'vision', title: '其中高画质张数', hint: '' } },
  } }
  const review: ResetReview = { scope: { protected: true }, title: '预览受保护设置', snapshot: 'synthetic', changes: [
    { key: 'vision.max_images_per_request', before: 2, after: 1, running: 0 },
    { key: 'vision.high_detail_images_per_request', before: 8, after: 3, running: 8 },
  ] }
  const markup = renderToStaticMarkup(<ResetPreview data={{ ...data, config: { vision: {
    max_images_per_request: 2, high_detail_images_per_request: 8,
  } }, pending_runtime: { 'vision.max_images_per_request': 0 }, schema: { properties: {
    ...data.schema.properties, vision,
  } } }} review={review} pending={false} error="" drafts={[]}
  onConfirm={() => undefined} onCancel={() => undefined} />)
  expect(markup).toContain('8 张（本次最多 2 张） → 3 张（本次最多 1 张）')
  expect(markup).toContain('当前运行值为 8 张（本次最多 0 张）')
})
