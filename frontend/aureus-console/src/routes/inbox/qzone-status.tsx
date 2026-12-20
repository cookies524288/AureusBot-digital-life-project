import { queryOptions } from '@tanstack/react-query'

import { queryKeys, platformStatusRefresh, platformStatusSignal } from '../../lib/query'
import { apiData } from '../../lib/api'
import { formatRecordTime } from '../timeline-data'

const actionLabels = { browse: '浏览', like: '点赞和取消', comment: '评论和回复', post: '发帖', delete: '删除自己的说说' }

interface QzoneStatus {
  checked_at?: string
  limits?: Record<keyof typeof actionLabels, {
    enabled: boolean; daily_limit: number; remaining: number; interval_seconds: number; wait_seconds: number; reason: string
  }>
  available?: boolean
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
  ...platformStatusRefresh,
  queryKey: queryKeys.qzoneStatus,
  queryFn: ({ signal }) => apiData<QzoneStatus>('/api/qzone/status', { signal: platformStatusSignal(signal) }),
})

function SpaceTime({ value }: { value: string | null }) {
  if (!value || !Number.isFinite(Date.parse(value))) return <>未知</>
  return <time dateTime={value}>{new Date(value).getFullYear()}年{formatRecordTime(value)}</time>
}

export function QzoneStatusPanel({ status }: { status: QzoneStatus }) {
  if (status.available === false) return <p role="status">暂时无法获取 QQ 空间实时状态</p>
  return <>
    <p>{status.enabled ? (status.connected ? '已连接' : '等待 QQ 连接') : '未启用'}</p>
    <p>查询时间 · <SpaceTime value={status.checked_at ?? null} />。以下是查询时的运行配置与额度，实际操作前会再次核验。</p>
    {status.limits && status.checked_at ? <ul>
      {(Object.keys(actionLabels) as (keyof typeof actionLabels)[]).map(key => {
        const item = status.limits?.[key]
        if (!item) return <li key={key}>{actionLabels[key]} · 状态未知</li>
        return <li key={key}><strong>{actionLabels[key]}</strong> · 许可{item.enabled ? '已开启' : '已关闭'}
          <p>{item.daily_limit < 0 ? '每日不限' : `今日剩余 ${item.remaining} / ${item.daily_limit}`} · 最短间隔 {item.interval_seconds} 秒</p>
          <p>{!status.enabled ? '空间服务已关闭' : !status.connected ? 'QQ 未连接' : item.reason}</p>
        </li>
      })}
    </ul> : <>
      <p>操作可用性未知 · 浏览最短间隔 {status.browse_cooldown_seconds} 秒</p>
      <p>运行许可 · 发布和删除自己的说说：{status.post_enabled ? '已开启' : '已关闭'} · 评论和回复：{status.comment_enabled ? '已开启' : '已关闭'}</p>
    </>}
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
