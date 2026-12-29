import { Badge, Board, Card, CardHeading, Disclosure, EmptyState, Facts, Inline, LoadingDots, Meter, Stack, Text, Timestamp } from '../../ui'
import { BoundedFeed, DashboardCard, StatusReadout } from '../../ui/Dashboard'
import type { ReactNode } from 'react'
import { formatRecordTime, type TimelinePage } from '../timeline-data'
import { TimelineItem } from '../timeline-item'
import { issueLevels, issueSources, type Issue, type MonitorOverview, type StatusFeed } from './monitor-data'
import { MemoCard } from './memo-card'
import { ImpulsePanel } from '../impulse-panel'
import { statusLines } from '../status-summary'

export function IssueCard({ issue }: { issue: Issue }) {
  const oneTime = issue.first_seen === issue.last_seen
  return <Card variant="issue" severity={issue.level} aria-label={issue.title}>
    <Stack gap="sm">
      <CardHeading title={issue.title} level={2} status={<Inline gap="xs">
        <Badge tone={issue.level === 'error' ? 'danger' : 'warn'}>{issueLevels[issue.level]}</Badge>
        <Badge>{issueSources[issue.source]}</Badge><Text>{issue.count} 次</Text>
      </Inline>} />
      <Facts items={[
        { label: '影响', value: issue.impact }, { label: '建议', value: issue.suggestion },
        { label: oneTime ? '时间' : '首次', value: <Timestamp value={issue.first_seen} label={formatRecordTime(issue.first_seen)} /> },
        { label: '最近', value: !oneTime ? <Timestamp value={issue.last_seen} label={formatRecordTime(issue.last_seen)} /> : null },
      ]} />
      <Disclosure summary="详情"><Facts items={[
        { label: '类别', value: issue.category }, { label: '模块', value: issue.module }, { label: '函数', value: issue.function },
      ]} /></Disclosure>
    </Stack>
  </Card>
}

interface StatusCardsProps {
  overview?: MonitorOverview
  feedback?: ReactNode
  loading?: ReactNode
}

function StatusCards({ overview, feedback, loading }: StatusCardsProps) {
  const energy = overview?.energy_level
  const energyText = !overview ? '—' : energy == null ? '不限' : `${Math.round(energy * 100)}%`
  const task = overview?.maintenance_paused ? '' : overview?.current_task?.trim()
  return <Board>
    <DashboardCard surface="panel" title="运行状态" actions={feedback}>
      <StatusReadout reserve="维护暂停中"
        signal={!overview ? undefined : overview.maintenance_paused ? 'paused' : overview.thinking ? 'thinking' : 'idle'}
        value={loading || (!overview ? '—' : overview.maintenance_paused ? '维护暂停中' : overview.thinking ? '正在想' : '空闲')} />
      <BoundedFeed label="任务说明" reserve="brief">
        {task && task !== '待机' && <Facts items={[{ label: '当前任务', value: <Text preserve>{task}</Text> }]} />}
      </BoundedFeed>
    </DashboardCard>
    <DashboardCard surface="panel" title="精力">
      <StatusReadout reserve="100%" value={loading ? <LoadingDots inline label="正在读取精力…" /> : energyText}
        detail={energy != null && overview?.energy_tier ? overview.energy_tier + '档' : undefined} />
      <Meter label="精力" percent={energy == null ? null : Math.round(energy * 100)} />
    </DashboardCard>
  </Board>
}

export function OverviewCards({ overview, feedback, loading, children }: StatusCardsProps & { children?: ReactNode }) {
  const summary = overview ? statusLines(overview).filter(Boolean) : []
  return <>
    <StatusCards overview={overview} feedback={feedback} loading={loading} />
    <Board>
      {overview ? <MemoCard memos={overview.memos ?? []} enabled={overview.memos_enabled !== false}
        maxItems={overview.memos_max_items} overCapacity={overview.memos_over_capacity} />
        : <DashboardCard surface="panel" title="备忘录">
          <BoundedFeed reserve="full" label="备忘录列表">{loading && <LoadingDots label="正在读取备忘录…" />}</BoundedFeed>
        </DashboardCard>}
      {children}
    </Board>
    {summary.length > 0 && <DashboardCard surface="panel" title="状态摘要">
      <Stack gap="xs">{summary.map((line, index) =>
        <Text preserve key={index}>{line}</Text>)}</Stack>
    </DashboardCard>}
    {overview && <ImpulsePanel surface="panel" thoughts={overview.thoughts} />}
  </>
}

export function FeedCard({ feed, data, notice, loading }: {
  feed: StatusFeed; data?: TimelinePage; notice: ReactNode; loading: ReactNode
}) {
  return <DashboardCard surface="panel" title={feed.title} actions={notice}>
    <BoundedFeed reserve="full" label={feed.title + '记录'}>
      {loading}
      {data && (data.records.length ? [...data.records].reverse().map(record =>
        <TimelineItem key={record.id} record={record.visibility === 'private' ? { ...record, visibility: 'user_only' } : record}
          inContext={false} feedbackId={record.recall_feedback_reply_id
            ?? (record.recall_feedback_available ? record.id : null)} />) : <EmptyState compact title={feed.empty} />)}
    </BoundedFeed>
  </DashboardCard>
}
