import { FieldHelp } from './field-help'
import type { ReactNode } from 'react'
import type { ConfigField } from './config-data'

const rows = [
  ['空间服务与好友范围', ['enabled', 'allowed_friend_account_ids']],
  ['浏览动态', ['browse_enabled', 'max_browses_per_day', 'browse_cooldown_seconds']],
  ['点赞和取消点赞', ['like_enabled', 'max_likes_per_day']],
  ['评论和回复', ['comment_enabled', 'max_comments_per_day', 'comment_cooldown_seconds']],
  ['发布说说', ['post_enabled', 'max_posts_per_day', 'post_cooldown_seconds']],
  ['可公开发布的图库', ['bot_work_directory']],
] as const

export function QzoneSettingsRows({ fields, render }: { fields: ConfigField[]; render: (field: ConfigField) => ReactNode }) {
  const remaining = new Map(fields.map(field => [field.field, field]))
  return <>
    {rows.map(([title, keys]) => {
      const items = keys.flatMap(key => {
        const field = remaining.get(key)
        remaining.delete(key)
        return field ? [field] : []
      })
      const limits = items.filter(field => field.field.endsWith('_per_day') || field.field.endsWith('_cooldown_seconds'))
      return items.length > 0 && <section key={title} aria-label={title}>
        <h5>{title === '点赞和取消点赞' ? <FieldHelp id="qzone-like-help" title={title}>两种操作共用每日额度，没有单独的最短间隔。</FieldHelp>
          : title === '发布说说' ? <FieldHelp id="qzone-post-help" title={title}>可能公开发布。好友筛选不会限定读者，实际可见范围取决于 QQ 空间。仅可删除已确认的己方说说，删帖尝试间隔 60 秒，不占用或返还发帖额度。</FieldHelp> : title}</h5>
        <div className="qq-settings-grid cfg-qq-fields">{items.filter(item => !limits.includes(item)).map(render)}</div>
        {!!limits.length && <details className="cfg-advanced">
          <summary>高级选项 · 已保存{limits.map(field => field.field.endsWith('_per_day')
            ? (field.original === -1 ? '每日不限' : '每日上限 ' + field.original + ' 次') : '最短间隔 ' + field.original + ' 秒').join(' · ')}</summary>
          <div className="qq-settings-grid cfg-qq-fields">{limits.map(render)}</div>
        </details>}
      </section>
    })}
    {[...remaining.values()].map(render)}
  </>
}
