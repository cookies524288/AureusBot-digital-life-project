import { Facts, Metrics } from '../ui'
import type { LiveRound } from './live-round-data'

export const timingLabels = {
  total_first_token_ms: '首字用时',
  total_end_to_end_ms: '收件至首次送达',
}

const stages: Record<keyof LiveRound['stage_timings'], string> = {
  channel_wait_ms: '通道收件等待',
  inbox_wait_ms: '收件箱等待',
  debounce_ms: '消息防抖',
  context_ms: '准备上下文',
  planner_ms: '规划',
  replyer_ms: '生成回复',
  split_ms: '回复分段',
  expression_recall_ms: '表达召回（其中）',
  memory_recall_ms: '记忆召回（其中）',
  gateway_wait_ms: '网关许可与安全检查（其中）',
  bookkeeping_ms: '网关账本与审计收尾（其中）',
  media_wait_ms: '识图等待（其中）',
  first_delivery_ms: '入队至首次送达',
  last_delivery_ms: '入队至最后送达',
}

export function durationText(milliseconds: number): string {
  return milliseconds >= 1000 ? `${(milliseconds / 1000).toFixed(2)} 秒` : `${Math.round(milliseconds)} 毫秒`
}

export function measured(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0
}

export function RoundTiming({ first, end, label }: { first: unknown, end: unknown, label?: string }) {
  return <Metrics label={label} items={[
    { label: timingLabels.total_first_token_ms, help: '从开始处理到首次确认送达。', value: measured(first) ? durationText(first) : undefined },
    { label: timingLabels.total_end_to_end_ms, help: '从通道收件到首次确认送达。', value: measured(end) ? durationText(end) : undefined },
  ]} />
}

export function stageValues(value: unknown, historical: [string, unknown][] = []) {
  if (!value || typeof value !== 'object') return []
  const rows = Object.entries(stages).flatMap(([key, label]) => {
    const time = (value as Record<string, unknown>)[key]
    return measured(time) ? [{ label, value: `${time} 毫秒` }] : []
  })
  for (const [key, time] of historical) {
    if (!Object.hasOwn(stages, key) && /^[a-z][a-z0-9_]*_ms$/.test(key) && measured(time)) {
      rows.push({ label: key.replaceAll('_', ' '), value: `${time} 毫秒` })
    }
  }
  return rows
}

export function hasRoundStages(value: unknown) {
  return stageValues(value).length > 0
}

export function RoundStages({ value }: { value: unknown }) {
  return <Facts items={stageValues(value)} />
}
