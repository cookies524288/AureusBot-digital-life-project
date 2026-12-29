import { Badge, CardHeading, Inline, ListRow, Meter, RecordList, Stack, Text, Timestamp } from '../ui'
import { DashboardCard } from '../ui/Dashboard'
import { formatRecordTime } from './timeline-data'

import type { EndpointResponse } from '../lib/typed-api'
type ImpulseOverview = Pick<EndpointResponse<'GET /api/overview'>, 'thoughts' | 'last_impulse'>

const thoughtLabels = { follow_up: '想跟进', curiosity: '想查查', share: '想分享', personal: '个人念头' }

export function ImpulsePanel({ thoughts, last_impulse, surface }: ImpulseOverview & { surface?: 'panel' }) {
  if (!thoughts?.length && !last_impulse) return null
  const showKinds = thoughts?.some(thought => thought.kind !== thoughts[0].kind)
  return <DashboardCard surface={surface} title="念头" label="自主活动">
    <Stack gap="sm">
      <RecordList label="念头">
        {(thoughts ?? []).map(thought => {
          const percent = Math.round(thought.passion * 100)
          return <ListRow key={thought.id}>
            <Stack gap="xs">
              <Inline gap="xs"><Text>{thought.title}</Text>{showKinds && <Badge>{thoughtLabels[thought.kind]}</Badge>}</Inline>
              <Inline gap="xs" wrap={false}>
                <Meter label={`热情度 ${thought.title}`} percent={percent} />
                <Text>{percent}%</Text>
              </Inline>
              {thought.due_at && <Text>计划时间 <Timestamp value={thought.due_at} label={formatRecordTime(thought.due_at)} /></Text>}
            </Stack>
          </ListRow>
        })}
      </RecordList>
      {last_impulse && <Stack gap="xs">
        <CardHeading title="最近一次自主冲动" />
        <Inline gap="sm" justify="between"><Badge tone="info">{last_impulse.label}</Badge>
          <Timestamp value={last_impulse.decided_at} label={formatRecordTime(last_impulse.decided_at)} />
        </Inline>
        <Text>{last_impulse.reason}</Text>
      </Stack>}
    </Stack>
  </DashboardCard>
}
