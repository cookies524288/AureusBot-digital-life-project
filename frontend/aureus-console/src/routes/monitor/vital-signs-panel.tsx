import type { EndpointResponse } from '../../lib/typed-api'
import { ShellIcon } from '../../shell-icons'
import { Badge, Grid, Inline, Stack, type StatusTone } from '../../ui'
import { OverviewTile } from '../overview-motion'
import { GradientMeter } from './gradient-meter'
import './vital-signs-panel.css'

type VitalSigns = NonNullable<EndpointResponse<'GET /api/overview'>['vital_signs']>

function VitalReading({ label, level, status, tone = 'neutral' }: {
  label: string; level?: number | null; status: string; tone?: StatusTone
}) {
  const percent = level == null ? null : Math.round(level * 100)
  return <Stack gap="sm">
    <Inline gap="sm" justify="between">
      <strong>{label}</strong>
      {status && <Badge tone={tone}>{status}</Badge>}
    </Inline>
    {percent != null && <Inline gap="sm" wrap={false}>
      <GradientMeter label={label} percent={percent} />
      <span>{percent}%</span>
    </Inline>}
  </Stack>
}

export function VitalSignsPanel({ signs }: { signs?: VitalSigns | null }) {
  if (!signs) return null
  const wearinessScope = signs.active_weariness_scope === 'private' ? '私聊'
    : signs.active_weariness_scope === 'group' ? '群聊' : ''
  return <OverviewTile label="生命节律与活力" className="vital-signs-panel">
    <Inline className="ov-card-head" justify="between" wrap={false}>
      <h2 className="ov-label"><ShellIcon name="pulse" />生命节律与活力</h2>
    </Inline>
      <Grid columns={2}>
        <VitalReading label="社交电量" level={signs.social_battery}
          status={signs.social_battery == null ? '已关闭' : signs.social_battery_low ? '偏低' : '充沛'}
          tone={signs.social_battery_low ? 'warn' : 'neutral'} />
        <VitalReading label="昼夜活力" level={signs.circadian_vitality}
          status={signs.circadian_label ?? '已关闭'} />
        <VitalReading label={wearinessScope ? `当前会话厌倦值 · ${wearinessScope}` : '当前会话厌倦值'}
          level={signs.active_weariness}
          status={signs.active_weariness == null ? '待机中' : signs.active_weariness_high ? '偏高' : '平稳'}
          tone={signs.active_weariness_high ? 'warn' : 'neutral'} />
        <VitalReading label="社交需求" level={signs.social_need}
          status={signs.social_need == null ? '已关闭' : signs.social_need_high ? '想聊天' : '平稳'}
          tone={signs.social_need_high ? 'info' : 'neutral'} />
        {signs.global_boredom != null && <Stack gap="sm">
          <VitalReading label="全局无聊值" level={signs.global_boredom}
            status={signs.global_boredom_high ? '无聊想找事' : signs.global_boredom >= 0.4 ? '有点闲' : '充实'}
            tone={signs.global_boredom_high ? 'warn' : 'neutral'} />
          {signs.last_boredom_relief && <small>最近解闷：{signs.last_boredom_relief}</small>}
        </Stack>}
      </Grid>
  </OverviewTile>
}
