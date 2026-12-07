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
        <Stack gap="sm">
          <VitalReading label="当前兴致（心流）" level={signs.flow_level}
            status={signs.flow_level == null ? '已关闭' : signs.flow_high ? '聊得兴起' : '平稳'}
            tone={signs.flow_high && signs.flow_level != null ? 'ok' : 'neutral'} />
          {signs.expression_pace != null && <small>防抖与打字时长 {Number(signs.expression_pace.toFixed(2))} 倍</small>}
        </Stack>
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
