import { Badge, Inline, Stack } from '../ui'
import { GradientMeter } from './monitor/gradient-meter'
import { OverviewTile } from './overview-motion'
import { formatRecordTime } from './timeline-data'
import './impulse-panel.css'

import type { EndpointResponse } from '../lib/typed-api'
type ImpulseOverview = Pick<EndpointResponse<'GET /api/overview'>, 'thoughts' | 'last_impulse'>

const thoughtLabels = { follow_up: '想跟进', curiosity: '想查查', share: '想分享', personal: '个人念头' }

export function ImpulsePanel({ thoughts, last_impulse }: ImpulseOverview) {
  if (!thoughts?.length && !last_impulse) return null
  return <OverviewTile className="impulse-panel" label="自主活动">
    <Stack gap="sm">
      <h2 className="ov-label">念头</h2>
      <ul className="impulse-items">
        {(thoughts ?? []).map(thought => {
          const percent = Math.round(thought.passion * 100)
          return <li key={thought.id}>
            <Stack gap="xs">
              <Inline gap="xs"><strong>{thought.title}</strong><Badge>{thoughtLabels[thought.kind]}</Badge></Inline>
              <Inline gap="xs" wrap={false}>
                <GradientMeter label={`热情度 · ${thought.title}`} percent={percent} role="meter" />
                <span>{percent}%</span>
              </Inline>
              {thought.due_at && <small>计划时间 <time dateTime={thought.due_at}>{formatRecordTime(thought.due_at)}</time></small>}
            </Stack>
          </li>
        })}
      </ul>
      {last_impulse && <Stack gap="xs">
        <h2 className="ov-label">最近一次自主冲动</h2>
        <Inline gap="sm" justify="between"><Badge tone="info">{last_impulse.label}</Badge>
          <time className="impulse-note" dateTime={last_impulse.decided_at}>{formatRecordTime(last_impulse.decided_at)}</time>
        </Inline>
        <p>{last_impulse.reason}</p>
      </Stack>}
    </Stack>
  </OverviewTile>
}
