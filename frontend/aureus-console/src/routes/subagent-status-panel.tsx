import type { EndpointResponse } from '../lib/typed-api'
import { Badge, Inline, Stack, type StatusTone } from '../ui'
import { OverviewTile } from './overview-motion'
import { formatRecordTime } from './timeline-data'
import { durationText } from './timeline-item'

type Subagents = NonNullable<EndpointResponse<'GET /api/overview'>['subagents']>
const statusLabels: Record<Subagents['recent'][number]['status'], [string, StatusTone]> = {
  running: ['运行中', 'info'],
  completed: ['已完成', 'ok'],
  failed: ['失败', 'danger'],
  timeout: ['超时', 'warn'],
  cancelled: ['已终止', 'neutral'],
}

export function SubagentStatusPanel({ subagents }: { subagents?: Subagents | null }) {
  if (!subagents || (!subagents.active_count && !subagents.recent.length)) return null
  return <OverviewTile className="ov-card" label="后台子代理">
    <Stack gap="sm">
      <Inline justify="between" gap="sm">
        <h2>后台子代理</h2>
        <Badge tone={subagents.active_count > 0 ? 'info' : 'neutral'}>运行中 {subagents.active_count} 项</Badge>
      </Inline>
      {!!subagents.recent.length && <ul className="ov-activity" aria-label="最近的后台子代理任务">
        {subagents.recent.map(task => {
          const [label, tone] = statusLabels[task.status]
          const timestamp = task.finished_at ?? task.started_at
          return <li key={task.task_id}>
            <Inline gap="sm">
              <Badge tone={tone}>{label}</Badge>
              <span>{durationText(task.duration_ms)} · {task.tool_calls} 次工具调用 · {task.rounds} 轮</span>
            </Inline>
            <time dateTime={timestamp}>{formatRecordTime(timestamp)}</time>
          </li>
        })}
      </ul>}
    </Stack>
  </OverviewTile>
}
