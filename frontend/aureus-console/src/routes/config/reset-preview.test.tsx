import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { ResetPreview, type ResetReview } from './reset-preview'
import type { ConfigData } from './config-data'

const data: ConfigData = {
  biochemical_sources: {}, chat_meme_glossary_count: 0,
  exists: true, readonly: [], no_default: [], password_sections: ['safety'], config: {},
  retention_warnings: { 'snapshots.max_total_megabytes': '启动时永久删除旧 ZIP，保留最新一份。' },
  schema: { properties: {
    safety: { properties: { monthly_token_limit: { type: 'integer', 'x-aureus-meta': { tab: 'safety', title: '每月用量', hint: '' } } } },
    qzone: { properties: { allowed_friend_account_ids: { type: 'array', 'x-aureus-meta': { tab: 'qq', title: '好友范围', hint: '' } } } },
    snapshots: { properties: { max_total_megabytes: { type: 'integer', 'x-aureus-meta': { tab: 'snapshots', title: '快照清理目标', hint: '' } } } },
  } },
}

test('J02 受保护预览同时列出实际后果、两份草稿和生效时间，不自动提交', () => {
  const review: ResetReview = { scope: { protected: true }, title: '预览受保护设置', snapshot: 'synthetic', changes: [
    { key: 'snapshots.max_total_megabytes', before: 4096, after: 1024, running: 4096 },
    { key: 'safety.monthly_token_limit', before: 500, after: null, running: null },
    { key: 'qzone.allowed_friend_account_ids', before: ['100123'], after: [], running: ['100123'] },
  ] }
  const markup = renderToStaticMarkup(<ResetPreview data={data} review={review} pending={false} error=""
    drafts={[['全站设置', { 'snapshots.max_total_megabytes': '300' }], ['QQ 设置', { 'qzone.allowed_friend_account_ids': '100456' }]]}
    onConfirm={() => { throw Error('unexpected write') }} onCancel={() => undefined} />)
  for (const consequence of ['4096 → 1024', '重启后生效', '启动时永久删除', '恢复后与当前运行值一致',
    '不限制每月用量', '100123', '不限制可互动的好友', '全站设置未保存', 'QQ 设置未保存', '100456', '当前网页密码']) {
    expect(markup).toContain(consequence)
  }
})
