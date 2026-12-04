import { queryOptions } from '@tanstack/react-query'

import { apiData } from '../../lib/api'

interface QzoneStatus {
  enabled: boolean
  connected: boolean
  post_enabled: boolean
  comment_enabled: boolean
  browse_cooldown_seconds: number
  feeds: { feed_id: string; author_name: string; content: string }[]
  actions: { action_kind: string; detail: string; recorded_at: string }[]
}

export const qzoneStatusOptions = queryOptions({
  queryKey: ['qzone', 'status'],
  queryFn: ({ signal }) => apiData<QzoneStatus>('/api/qzone/status', { signal }),
})

export function QzoneStatusPanel({ status }: { status: QzoneStatus }) {
  return <>
    <p>{status.enabled ? (status.connected ? '已连接' : '等待 QQ 连接') : '未启用'}</p>
    <p>浏览冷却 {status.browse_cooldown_seconds} 秒</p>
    <p>发说说：{status.post_enabled ? '已开启，仍需批准' : '已关闭'} · 评论：{status.comment_enabled ? '已开启，仍需批准' : '已关闭'}</p>
    {status.feeds.map(feed => <article key={feed.feed_id}><strong>{feed.author_name}</strong><p>{feed.content}</p></article>)}
    {status.actions.map((action, index) => <p key={`${action.recorded_at}-${index}`}>{action.detail}</p>)}
  </>
}
