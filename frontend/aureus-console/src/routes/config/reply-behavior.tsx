import { Select, Text } from '../../ui'
import type { ModelsView } from '../models/models-data'
import type { ConfigField } from './config-data'
import type { Entry } from './runtime-draft'

type Values = Record<string, unknown>

export function planningMode(stream: boolean, count: number) {
  return !stream ? 'ordinary' : count > 0 ? 'interrupt' : 'stream'
}

export function modeValues(mode: string, count: number) {
  return { stream: mode !== 'ordinary', count: mode === 'stream' ? 0 : mode === 'ordinary' ? count : Math.max(1, count) }
}

export function planningControl(
  field: ConfigField, id: string, fields: ConfigField[], draft: Values, models: ModelsView | undefined,
  change: (entries: Entry[]) => void,
) {
  const value = (name: string) => draft[name] ?? fields.find(item => item.key === name)?.original
  if (field.key === 'heartbeat.planner_subagent_organ') {
    const selected = String(value(field.key) ?? '')
    const available = models?.applied_organs
    const names = new Set([...(available ?? []), ...Object.keys(models?.config.organs ?? {}).filter(key => models?.eligible_models[key]?.length)])
    if (selected) names.add(selected)
    return <Select id={id} aria-label={field.title} aria-describedby={id + '-hint'} value={selected} onChange={e => change([[field, e.target.value]])}
      options={[{ value: '', label: '沿用规划器' }, ...[...names].map(name => ({ value: name, label: name }))]} />
  }
  if (!['heartbeat.planner_message_steering', 'heartbeat.planner_steering_max_interrupts'].includes(field.key)) return null
  const countField = fields.find(item => item.key === 'heartbeat.planner_steering_max_interrupts')
  if (!countField) return null
  const count = Number(value(countField.key))
  const mode = planningMode(Boolean(value('heartbeat.planner_message_steering')), count)
  if (field === countField) {
    if (mode !== 'interrupt') return <Text id={id} aria-label={field.title} aria-describedby={id + '-hint'} tabIndex={-1}>{count} 次（未启用）</Text>
    return <Select id={id} aria-label={field.title} aria-describedby={id + '-hint'} value={count} onChange={e => change([[field, e.target.value]])}
      options={Array.from({ length: countField.schema.maximum ?? 20 }, (_, i) =>
        ({ value: String(i + 1), label: (i + 1) + ' 次' }))} />
  }
  return <Select id={id} aria-label={field.title} aria-describedby={id + '-hint'} value={mode} onChange={e => {
    const next = modeValues(e.target.value, count)
    const entries: Entry[] = [[field, next.stream]]
    if (next.count !== count) entries.push([countField, String(next.count)])
    change(entries)
  }} options={[
    { value: 'ordinary', label: '普通规划' },
    { value: 'stream', label: '流式接收，不打断' },
    { value: 'interrupt', label: '流式接收，允许打断重来' },
  ]} />
}

const waits: Record<string, [number, number, number]> = { off: [0, 0, 0], fast: [1, 3, 1], natural: [2, 5, 2], steady: [4, 7, 4] }

export function replyExample(key: string, fields: ConfigField[], draft: Values, models?: ModelsView) {
  const value = (name: string) => draft[name] ?? fields.find(item => item.key === name)?.original
  const number = (name: string) => Number(value('heartbeat.' + name))
  if (key === 'heartbeat.planner_subagent_organ') {
    if (!value('heartbeat.planner_subagent_enabled')) return '已选择关闭委派，保留模型设置。'
    if (!models?.applied_organs) return '运行中的分工未知。'
    const active = String(value(key) || models.planner_organ || 'planner')
    return models.applied_organs.includes(active) ? '所选分工已接管。' : '所选分工当前不可用，请检查模型分工。'
  }
  if (key === 'heartbeat.reply_review_max_vetoes') {
    const cap = number('reply_review_max_vetoes')
    const at = number('reply_review_escalate_at')
    if (at > cap) return `第 ${at} 次才提醒，已超过 ${cap} 次上限，不会生效。可在高级选项中调整。`
    if (at === cap) return '仅在最后一次重新考虑时提醒简答或结束。'
  }
  if (key === 'heartbeat.message_debounce_mode') {
    const profile = waits[String(value(key))]
    if (!profile) return
    const [quiet, active, same] = profile
    const fatigue = value('body.fatigue_enabled') && value('body.fatigue_batch_seconds')
    return `常速下单条文字约等 ${quiet}–${active} 秒。同一人连续发消息时，再等约 ${same} 秒。整批最多等 8 秒，点名时最多等 1 秒。` +
      (fatigue ? `疲劳较高时还可能从最早来信起攒到 ${fatigue} 秒。` : '') + '不含模型耗时。'
  }
  if (key !== 'heartbeat.typing_delay_enabled') return
  if (!value('heartbeat.split_reply_enabled') || !value(key)) return '没有额外分段打字等待。'
  const base = 2 * number('typing_han_seconds') + 3 * number('typing_other_seconds')
  const estimate = (bound: string) => (base + number('typing_jitter_' + bound + '_seconds')) / number('typing_speed_multiplier')
  const min = estimate('min')
  const max = estimate('max')
  if (![min, max].every(Number.isFinite) || min > max) return '请核对打字速度和随机等待范围。'
  return `以常速发送“你好OK!”为第二段时，约等 ${min.toFixed(2)}–${max.toFixed(2)} 秒。首段不等，不含模型耗时。` +
    (value('heartbeat.typing_hurry_on_new_message') ? `同会话新来信可把每段等待压到最多 ${number('typing_hurry_seconds')} 秒。` : '')
}
