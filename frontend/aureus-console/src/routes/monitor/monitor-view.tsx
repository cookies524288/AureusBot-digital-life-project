import { Card, Disclosure, EmptyState, Grid, Inline, ScrollEdge, Stack } from '../../ui'
import { useRef, type ReactNode } from 'react'
import { useOverviewTilt } from '../overview-motion'
import { formatRecordTime, type TimelinePage } from '../timeline-data'
import { TimelineItem } from '../timeline-item'
import { issueLevels, issueSources, type Issue, type MonitorOverview, type StatusFeed } from './monitor-data'
import { GradientMeter } from './gradient-meter'
import { MemoCard } from './memo-card'
import { ImpulsePanel } from '../impulse-panel'

export function IssueCard({ issue }: { issue: Issue }) {
  return <Card role="article" className="monitor-issue" data-issue-key={issue.key} data-level={issue.level}>
    <h2>{issue.title} · {issueLevels[issue.level]} · {issueSources[issue.source]} · {issue.count} 次</h2>
    <p>首次 <time dateTime={issue.first_seen}>{formatRecordTime(issue.first_seen)}</time>｜最近{' '}
      <time dateTime={issue.last_seen}>{formatRecordTime(issue.last_seen)}</time></p>
    <p>影响：{issue.impact}</p>
    <p>建议：{issue.suggestion}</p>
    <Disclosure summary="详情">
      <p>{[issue.category, issue.module, issue.function].filter(Boolean).join(' · ')}</p>
    </Disclosure>
  </Card>
}

function StatusCard({ title, label, actions, children, full = false }: {
  title: string; label: string; actions?: ReactNode; children: ReactNode; full?: boolean
}) {
  return <Card role="region" className={`monitor-card${full ? ' monitor-state' : ''}`} aria-label={label}>
    <header className="monitor-card-bar"><h2>{title}</h2>{actions}</header>
    <div className="monitor-card-body">{children}</div>
  </Card>
}

export function StatusView({ children }: { children: ReactNode }) {
  const statusContent = useRef<HTMLDivElement>(null)
  useOverviewTilt(statusContent)
  return <Stack ref={statusContent} className="monitor-status-content">
    <Grid className="monitor-status-grid">{children}</Grid>
  </Stack>
}

export function OverviewCards({ overview }: { overview: MonitorOverview }) {
  const energy = overview.energy_level
  const energyText = energy == null ? '不限' : `${Math.round(energy * 100)}%`
  return <>
    <StatusCard title="运行状态" label="运行状态"><Inline className="monitor-readout" wrap={false}>
      <span className={`monitor-state-dot${!overview.thinking && !overview.maintenance_paused ? ' ui-anim-status-pulse' : ''}`} data-busy={overview.thinking && !overview.maintenance_paused}
        data-paused={overview.maintenance_paused || undefined} aria-hidden="true" />
      <span>{overview.maintenance_paused ? '维护暂停中' : overview.thinking ? '正在想' : '空闲'}</span></Inline>
      <p className="monitor-task">当前任务：<span>{overview.maintenance_paused ? '—' : overview.current_task || '待机'}</span></p>
    </StatusCard>
    <StatusCard title="能量" label="能量"><Inline className="monitor-readout" wrap={false}>{energyText}</Inline>
      <GradientMeter label="能量" percent={Math.round((energy ?? 1) * 100)} role="meter" />
      <p className="monitor-tier">档位：{overview.energy_tier || '无'}</p>
    </StatusCard>
    <StatusCard title="状态摘要" label="状态摘要" full><div className="monitor-state-lines">
      {overview.state_text.split('\n').filter(line => line.trim()).map((line, index) => <div key={index}>{line}</div>)}
    </div></StatusCard>
    <ImpulsePanel thoughts={overview.thoughts} />
    <MemoCard memos={overview.memos ?? []} enabled={overview.memos_enabled !== false}
      maxItems={overview.memos_max_items} overCapacity={overview.memos_over_capacity} />
  </>
}

export function FeedCard({ feed, data, notice }: {
  feed: StatusFeed; data?: TimelinePage; notice: ReactNode
}) {
  return <StatusCard title={feed.title} label={feed.title}>
    {notice}
    {data && <ScrollEdge><div className="monitor-feed">
      {data.records.length ? [...data.records].reverse().map(record =>
        <TimelineItem key={record.id} record={record.visibility === 'private' ? { ...record, visibility: 'user_only' } : record}
          inContext={false} feedbackId={record.recall_feedback_reply_id
            ?? (record.recall_feedback_available ? record.id : null)} />) : <EmptyState compact title={feed.empty} />}
    </div></ScrollEdge>}
  </StatusCard>
}
