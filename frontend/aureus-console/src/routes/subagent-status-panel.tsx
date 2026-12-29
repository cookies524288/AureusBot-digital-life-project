import type { EndpointResponse } from '../lib/typed-api'
import { ActivityList, Badge, Inline, Text, type StatusTone } from '../ui'
import { DashboardCard } from '../ui/Dashboard'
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
  return <DashboardCard title="后台子代理" status={subagents.active_count > 0 &&
    <Badge tone="info">运行中 {subagents.active_count} 项</Badge>}>
      {!!subagents.recent.length && <ActivityList label="最近的后台子代理任务"
        items={subagents.recent.map(task => {
          const [label, tone] = statusLabels[task.status]
          const timestamp = task.finished_at ?? task.started_at
          return { id: task.task_id, dateTime: timestamp, time: formatRecordTime(timestamp), title: <Inline gap="sm">
              <Badge tone={tone}>{label}</Badge>
              <Text>{durationText(task.duration_ms)}</Text><Text>{task.tool_calls} 次工具调用</Text><Text>{task.rounds} 轮</Text>
            </Inline> }
        })} />}
  </DashboardCard>
}
