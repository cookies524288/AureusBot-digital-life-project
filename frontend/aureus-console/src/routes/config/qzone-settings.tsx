import { CardHeading, Disclosure, FieldHelp, Stack, Text } from '../../ui'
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
      return items.length > 0 && <Stack key={title} role="region" aria-label={title}>
        <CardHeading level={4} title={title === '点赞和取消点赞' ? <FieldHelp id="qzone-like-help" title={title}>两种操作共用每日额度，无单独间隔限制。</FieldHelp>
          : title === '发布说说' ? <FieldHelp id="qzone-post-help" title={title}>
            说说可能公开，好友筛选无法限制读者。
            <Disclosure summary="发布与删除规则">
              <Text>可见范围由 QQ 空间决定。</Text>
              <Text>仅可删除平台确认由自己发布的说说。</Text>
              <Text>删帖尝试间隔 60 秒，不占用或返还发帖额度。</Text>
            </Disclosure>
          </FieldHelp> : title} />
        {items.filter(item => !limits.includes(item)).map(render)}
        {!!limits.length && <Disclosure data-advanced-options="" summary="高级选项">
          {limits.map(field => <Text key={field.key}>已保存{field.field.endsWith('_per_day')
            ? (field.original === -1 ? '每日不限' : '每日上限 ' + field.original + ' 次') : '最短间隔 ' + field.original + ' 秒'}</Text>)}
          {limits.map(render)}
        </Disclosure>}
      </Stack>
    })}
    {[...remaining.values()].map(render)}
  </>
}
