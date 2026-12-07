import type { EndpointResponse } from '../lib/typed-api'
import { Badge, Inline, Stack } from '../ui'
import { GradientMeter } from './monitor/gradient-meter'
import { OverviewTile } from './overview-motion'
import { formatRecordTime } from './timeline-data'
import './impulse-panel.css'

type ImpulseOverview = Pick<EndpointResponse<'GET /api/overview'>, 'open_loops' | 'last_impulse'>

const loopLabels = { follow_up: '想跟进', curiosity: '想查查', share: '想分享', personal: '个人念头' }

export function ImpulsePanel({ open_loops, last_impulse }: ImpulseOverview) {
  if (!open_loops?.length && !last_impulse) return null
  return <OverviewTile className="impulse-panel" label="自主活动">
    <Stack gap="sm">
      <h2 className="ov-label">正在惦记的事</h2>
      {open_loops?.length ? <ul className="impulse-items">
        {open_loops.map(loop => {
          const percent = Math.round(loop.passion * 100)
          return <li key={loop.id}>
            <Stack gap="xs">
              <Inline gap="xs"><strong>{loop.title}</strong><Badge>{loopLabels[loop.kind]}</Badge></Inline>
              <Inline gap="xs" wrap={false}>
                <GradientMeter label={`热情度 · ${loop.title}`} percent={percent} role="meter" />
                <span>{percent}%</span>
              </Inline>
              {loop.due_at && <small>计划时间 <time dateTime={loop.due_at}>{formatRecordTime(loop.due_at)}</time></small>}
            </Stack>
          </li>
        })}
      </ul> : <p className="impulse-note">暂无未完念头</p>}
      {last_impulse && <Stack gap="xs">
        <h2 className="ov-label">最近一次自主冲动</h2>
        <Inline gap="sm" justify="between">
          <Badge tone="info">{last_impulse.label}</Badge>
          <time className="impulse-note" dateTime={last_impulse.decided_at}>{formatRecordTime(last_impulse.decided_at)}</time>
        </Inline>
        <p>{last_impulse.reason}</p>
      </Stack>}
    </Stack>
  </OverviewTile>
}
