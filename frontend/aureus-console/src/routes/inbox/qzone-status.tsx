import { queryOptions } from '@tanstack/react-query'

import { apiData } from '../../lib/api'
import { formatRecordTime } from '../timeline-data'

interface QzoneStatus {
  enabled: boolean
  connected: boolean
  post_enabled: boolean
  comment_enabled: boolean
  browse_cooldown_seconds: number
  feeds: {
    feed_id: string
    author_name: string
    content: string
    published_at: string | null
    first_seen_at: string
  }[]
  actions: { action_kind: string; detail: string; recorded_at: string }[]
}

export const qzoneStatusOptions = queryOptions({
  queryKey: ['qzone', 'status'],
  queryFn: ({ signal }) => apiData<QzoneStatus>('/api/qzone/status', { signal }),
})

function SpaceTime({ value }: { value: string | null }) {
  if (!value || !Number.isFinite(Date.parse(value))) return <>未知</>
  return <time dateTime={value}>{new Date(value).getFullYear()}年{formatRecordTime(value)}</time>
}

export function QzoneStatusPanel({ status }: { status: QzoneStatus }) {
  return <>
    <p>{status.enabled ? (status.connected ? '已连接' : '等待 QQ 连接') : '未启用'}</p>
    <p>浏览冷却 {status.browse_cooldown_seconds} 秒</p>
    <p>发布和删除自己的说说：{status.post_enabled ? '已开启' : '已关闭'} · 评论和回复：{status.comment_enabled ? '已开启' : '已关闭'}</p>
    {status.feeds.map(feed => <article key={feed.feed_id}>
      <strong>{feed.author_name}</strong>
      <p><small>发布时间：<SpaceTime value={feed.published_at} /> · 首次看到：<SpaceTime value={feed.first_seen_at} /></small></p>
      <p>{feed.content}</p>
    </article>)}
    {status.actions.map((action, index) => <p key={`${action.recorded_at}-${index}`}>
      <small><SpaceTime value={action.recorded_at} /></small> {action.detail}
    </p>)}
  </>
}
