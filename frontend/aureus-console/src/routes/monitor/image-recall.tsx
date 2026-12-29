import type { components } from '../../lib/generated/api-types'
import { Facts, StageRow } from '../../ui'

type Snapshot = components['schemas']['LiveImageRecall']
const states: Record<Snapshot['status'], string> = {
  waiting: '等待本地检索', empty: '没有匹配', ok: '找到匹配', timeout: '本次请求前未就绪',
  cancelled: '已取消', failed: '检索失败', stale: '原件已变化', budget: '预算不足',
  unavailable: '来源不可用', disabled: '已关闭',
}
const vectorStates: Record<NonNullable<Snapshot['visual_status']>, string> = {
  ready: '可用', stale: '索引已过期', unavailable: '不可用', cancelled: '已取消',
}
const exclusions: Record<Snapshot['excluded'][number]['reason'], string> = {
  current_turn: '本轮图片', sender: '发送者不符', stale: '原件已变化', ineligible: '不符合条件',
}

function count(value: unknown, unit = '') {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0 ? `${value}${unit}` : undefined
}

function references(value: unknown) {
  if (!Array.isArray(value) || !value.every(item => typeof item === 'string' && /^[a-f0-9]{12}$/.test(item))) return
  return value.length ? value.join('\n') : '未引用'
}

export function ImageRecall({ value }: { value: unknown }) {
  if (!value || typeof value !== 'object') return null
  const trace = value as Partial<Snapshot>
  if (!trace.status || !Object.hasOwn(states, trace.status)) return null
  const skipped = Array.isArray(trace.excluded) ? trace.excluded.flatMap(item =>
    item && Object.hasOwn(exclusions, item.reason) ? [{ label: `排除${exclusions[item.reason]}`, value: count(item.count) }] : []) : []
  const facts = [
    { label: '查询', value: count(trace.queries, ' 次') },
    { label: '同图候选', value: count(trace.exact_candidates) },
    { label: '相似候选', value: count(trace.visual_candidates) },
    { label: '有效关联', value: count(trace.targets) },
    { label: '相似图片索引', value: trace.visual_status && Object.hasOwn(vectorStates, trace.visual_status)
      ? vectorStates[trace.visual_status] : undefined },
    ...skipped,
    { label: '检索', value: count(trace.elapsed_ms, ' 毫秒') },
    { label: '整理输入', value: count(trace.fit_ms, ' 毫秒') },
    { label: '复用', value: count(trace.reused, ' 次') },
    { label: '额外模型请求', value: count(trace.attempts, ' 次') },
    { label: '规划引用字数', value: count(trace.planner_chars, ' 字') },
    { label: '规划引用', value: references(trace.planner) },
    { label: '回复引用字数', value: count(trace.replyer_chars, ' 字') },
    { label: '回复引用', value: references(trace.replyer) },
  ]
  return <StageRow label="图片记忆" status={states[trace.status]} reason={trace.late ? '结果晚到' : undefined}
    tone={trace.status === 'failed' ? 'error' : trace.status === 'cancelled' ? 'cancelled' : 'neutral'}>
    {facts.some(item => item.value != null) && <Facts items={facts} />}
  </StageRow>
}
