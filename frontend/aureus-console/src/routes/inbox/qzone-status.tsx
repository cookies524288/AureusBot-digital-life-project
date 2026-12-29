import { Badge, CardHeading, Facts, ListRow, RecordList, Stack, Text, Timestamp } from '../../ui'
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
  return <Timestamp value={value} label={new Date(value).getFullYear() + '年' + formatRecordTime(value)} />
}

export function QzoneStatusPanel({ status }: { status: QzoneStatus }) {
  if (status.available === false) return <Text role="status">暂时无法获取 QQ 空间实时状态</Text>
  return <Stack>
    <Facts items={[
      { label: '连接', value: status.enabled ? (status.connected ? '已连接' : '等待 QQ 连接') : '未启用' },
      { label: '查询时间', value: <SpaceTime value={status.checked_at ?? null} /> },
    ]} />
    {status.limits && status.checked_at ? <RecordList label="操作额度">
      {(Object.keys(actionLabels) as (keyof typeof actionLabels)[]).map(key => {
        const item = status.limits?.[key]
        return <ListRow key={key}>
          <CardHeading level={4} title={actionLabels[key]} status={<Badge>
            {item ? item.enabled ? '许可已开启' : '许可已关闭' : '状态未知'}
          </Badge>} />
          {item && <Facts items={[
            { label: '今日剩余', value: item.daily_limit < 0 ? '每日不限' : item.remaining + ' / ' + item.daily_limit },
            { label: '最短间隔', value: item.interval_seconds + ' 秒' },
            { label: '查询时状态', value: status.enabled && status.connected ? item.reason : undefined },
          ]} />}
        </ListRow>
      })}
    </RecordList> : <Facts items={[
      { label: '操作可用性', value: '未知' },
      { label: '浏览最短间隔', value: status.browse_cooldown_seconds + ' 秒' },
      { label: '发布和删除自己的说说', value: status.post_enabled ? '已开启' : '已关闭' },
      { label: '评论和回复', value: status.comment_enabled ? '已开启' : '已关闭' },
    ]} />}
    {status.feeds.length > 0 && <RecordList label="空间动态">{status.feeds.map(feed => <ListRow key={feed.feed_id}>
      <CardHeading level={4} title={feed.author_name} />
      <Text preserve>{feed.content}</Text>
      <Facts items={[
        { label: '发布时间', value: <SpaceTime value={feed.published_at} /> },
        { label: '首次看到', value: <SpaceTime value={feed.first_seen_at} /> },
      ]} />
    </ListRow>)}</RecordList>}
    {status.actions.length > 0 && <RecordList label="空间操作">{status.actions.map((action, index) =>
      <ListRow key={action.recorded_at + '-' + index}>
        <SpaceTime value={action.recorded_at} />
        <Text preserve>{action.detail}</Text>
      </ListRow>)}</RecordList>}
  </Stack>
}
