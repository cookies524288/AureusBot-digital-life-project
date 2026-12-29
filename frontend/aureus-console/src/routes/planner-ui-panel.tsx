import type { EndpointResponse } from '../lib/typed-api'
import { Badge, Inline, Stack, Text } from '../ui'
import { DashboardCard } from '../ui/Dashboard'
import { channelNames } from './timeline-data'

type PlannerUiState = NonNullable<EndpointResponse<'GET /api/overview'>['planner_ui_state']>

export function PlannerUiPanel({ state }: { state?: PlannerUiState | null }) {
  if (!state) return null
  const { mode, platform, kind, conversation_name: name, unread_total: unread } = state
  const location = {
    lobby: '在大厅浏览',
    in_conversation: name ? `在「${name}」窗口中` : '在会话窗口中',
    idle: '空闲',
  }[mode]
  const conversationKind = kind === 'group' ? '群聊' : kind === 'private' ? '私聊' : ''
  return <DashboardCard title="聊天界面">
    <Inline justify="between" gap="sm" role="status" aria-atomic="true">
      <Stack gap="xs">
        <Text>{location}</Text>
        {mode === 'in_conversation' && <Inline gap="xs">
          {platform && <Badge>{channelNames[platform] ?? platform}</Badge>}
          {conversationKind && <Badge>{conversationKind}</Badge>}
        </Inline>}
      </Stack>
      <Badge tone={unread > 0 ? 'danger' : 'neutral'}>全局未读 {unread} 条</Badge>
    </Inline>
  </DashboardCard>
}
