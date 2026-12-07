import type { EndpointResponse } from '../lib/typed-api'
import { Badge, Inline } from '../ui'
import { OverviewTile } from './overview-motion'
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
  const context = mode === 'in_conversation'
    ? [platform && (channelNames[platform] ?? platform), conversationKind].filter(Boolean).join(' · ')
    : ''

  return <OverviewTile label="聊天界面">
    <h2 className="ov-label">聊天界面</h2>
    <Inline className="ov-state" justify="between" gap="sm" role="status" aria-atomic="true">
      <div><strong>{location}</strong>{context && <p className="ov-period">{context}</p>}</div>
      <Badge tone={unread > 0 ? 'danger' : 'neutral'}>全局未读 {unread} 条</Badge>
    </Inline>
  </OverviewTile>
}
