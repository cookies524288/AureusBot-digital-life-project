import type { ConfigField } from './config-data'

interface Modes {
  labels: Record<string, string>
  minimum?: number
}

const unlimited = { labels: { '': '不限额度' } }
export const modes: Record<string, Modes> = {
  'heartbeat.planner_context_max_tokens': { labels: { 0: '自动' } },
  'heartbeat.inbox_idle_before_reading_seconds': { labels: { 0: '无需等待' }, minimum: 30 },
  'heartbeat.inbox_residence_seconds': { labels: { 0: '关闭驻留' }, minimum: 30 },
  'web.inbound_queue_limit': { labels: { 0: '不限队列长度' }, minimum: 10 },
  'web.loop_stall_log_seconds': { labels: { 0: '关闭日志' }, minimum: 0.1 },
  'vision.max_images_per_request': { labels: { 0: '不附图' } },
  'vision.text_image_wait_seconds': { labels: { 0: '不等待' } },
  'qzone.max_browses_per_day': { labels: { '-1': '不限次数', 0: '禁止浏览' } },
  'qzone.max_comments_per_day': { labels: { 0: '禁止评论' } },
  'qzone.max_likes_per_day': { labels: { 0: '禁止点赞' } },
  'qzone.max_posts_per_day': { labels: { 0: '禁止发帖' } },
  'safety.monthly_token_limit': unlimited,
  'safety.max_calls_per_minute': unlimited,
  'safety.model_test_calls_per_minute': unlimited,
}

export function numericHint(field: ConfigField, raw: string) {
  const mode = modes[field.key]
  const named = mode?.labels[raw]
  const min = mode?.minimum ?? field.schema.minimum
  const max = field.schema.maximum
  const value = Number(raw)
  const seconds = field.key.endsWith('_seconds')
  const unit = seconds ? '秒' : field.key.endsWith('_hours') ? '小时' : field.key.endsWith('_days') ? '天'
    : field.key.endsWith('_minutes') ? '分钟' : field.key === 'safety.monthly_token_limit' ? 'Token' : ''
  const range = min != null && max != null ? `${min}–${max} ${unit}` : unit
  const duration = seconds && value >= 60 ? `约 ${Number((value / 60).toFixed(3))} 分钟` : ''
  const percentage = !named && raw && Number.isFinite(value) && /概率|比例|占比/.test(field.title)
    && (field.schema.maximum ?? 2) <= 1
    ? value.toLocaleString('zh-CN', { style: 'percent', maximumFractionDigits: 12 }) : ''
  return [named, mode?.minimum && '0 或', range, duration, percentage].filter(Boolean).join(' ')
}
