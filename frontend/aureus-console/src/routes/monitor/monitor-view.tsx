import { formatRecordTime } from '../timeline-data'
import { TimelineItem } from '../timeline-item'
import { issueLevels, issueSources, statusFeeds, type Issue, type MonitorStatus } from './monitor-data'

export function IssueCard({ issue }: { issue: Issue }) {
  return <article className="monitor-issue" data-issue-key={issue.key} data-level={issue.level}>
    <h2>{issue.title} · {issueLevels[issue.level]} · {issueSources[issue.source]} · {issue.count} 次</h2>
    <p>首次 <time dateTime={issue.first_seen}>{formatRecordTime(issue.first_seen)}</time>｜最近{' '}
      <time dateTime={issue.last_seen}>{formatRecordTime(issue.last_seen)}</time></p>
    <p>影响：{issue.impact}</p>
    <p>建议：{issue.suggestion}</p>
    <details><summary>详情</summary>
      <p>{[issue.category, issue.module, issue.function].filter(Boolean).join(' · ')}</p>
    </details>
  </article>
}

export function StatusView({ status }: { status: MonitorStatus }) {
  const { overview, feeds } = status
  const energy = overview.energy_level
  const energyText = energy == null ? '不限' : `${Math.round(energy * 100)}%`
  return <div className="monitor-status-grid">
    <section className="monitor-card"><h2>运行状态</h2><strong className="monitor-readout">
      {overview.thinking ? '正在想' : '空闲'}</strong><p>当前任务：{overview.current_task || '待机'}</p></section>
    <section className="monitor-card"><h2>能量</h2><strong className="monitor-readout">{energyText}</strong>
      <progress aria-label="能量" value={energy ?? 1} max={1} /><p>档位：{overview.energy_tier || '无'}</p></section>
    <section className="monitor-card monitor-state"><h2>当前状态</h2>
      {overview.state_text.split('\n').filter(line => line.trim()).map((line, index) => <p key={index}>{line}</p>)}
    </section>
    {statusFeeds.map((feed, index) => <section className="monitor-card" key={feed.id} aria-labelledby={`monitor-${feed.id}`}>
      <h2 id={`monitor-${feed.id}`}>{feed.title}</h2>
      {feeds[index].error !== undefined ? <p role="alert" className="monitor-error">{feeds[index].error}</p>
        : feeds[index].data!.records.length ? [...feeds[index].data!.records].reverse().map(record =>
          <TimelineItem key={record.id} record={record.visibility === 'private' ? { ...record, visibility: 'user_only' } : record}
            inContext={false} feedbackId={record.recall_feedback_reply_id
              ?? (record.recall_feedback_available ? record.id : null)} />) : <p>{feed.empty}</p>}
    </section>)}
    <p className="monitor-unavailable">暂未提供身体信号曲线、激素曲线和花费。</p>
  </div>
}
