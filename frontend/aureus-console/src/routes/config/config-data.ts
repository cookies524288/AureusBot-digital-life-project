import { queryOptions } from '@tanstack/react-query'

import { ApiError } from '../../lib/api'
import type { components } from '../../lib/generated/api-types'
import { typedGet, type EndpointResponse } from '../../lib/typed-api'
import { configSections } from './fields'
import { qqGroups } from './qq-fields'
import { settingHints } from './setting-hints'
import { modes } from './value-modes'
import { parseRows, structuredLabels } from './structured-values'

export type SchemaNode = components['schemas']['RuntimeSchemaNode']
export type ConfigData = EndpointResponse<'GET /api/config'>

export interface ConfigField {
  key: string; section: string; field: string; title: string; hint: string
  schema: SchemaNode; original: unknown; readonly: boolean; canRestore: boolean
  tab: string; group: string; effect: 'live' | 'restart'; choiceLabels?: Record<string, string>
  readonlyReason?: string; dependsOn?: string; source?: string; defaultValue: unknown
}

export const configKey = ['config', 'runtime'] as const
export const memoLimitKey = 'heartbeat.memos_max_items'

export function lowersActiveLimit(field: ConfigField, value: unknown, data: ConfigData) {
  return field.key === memoLimitKey && Number(value) < Number(data.pending_runtime?.[field.key] ?? field.original)
}

export function retentionReduction(field: ConfigField, value: unknown, data: ConfigData) {
  return lowersActiveLimit(field, value, data)
    || Boolean(data.retention_warnings?.[field.key] && Number(value) < Number(field.original))
}
export const challengeKey = ['config', 'qq-challenge'] as const
export const configOptions = queryOptions({ queryKey: configKey,
  queryFn: ({ signal }) => typedGet('/api/config', { signal }), staleTime: 30_000 })

export const fontField = { key: 'aureus-font', tab: '', title: '界面字体', hint: '切换字体后在当前浏览器立即生效。' }

export function accessDenied(error: unknown) {
  return error instanceof ApiError && (error.status === 401 || error.status === 403)
}

export function configError(error: unknown) {
  return error instanceof Error ? error.message : '设置请求失败。'
}

export function configSection(config: ConfigData['config'], section: string): Record<string, unknown> {
  if (!section) return config
  const value = config[section]
  return value && typeof value === 'object' ? value as Record<string, unknown> : {}
}

function configPath(key: string) {
  const [first, field] = key.split('.')
  return field ? [first, field] as const : ['', first] as const
}

/** 取 JSON Schema 声明的配置项，键沿用 TOML 实际路径。 */
function schemaFields(schema: SchemaNode) {
  return Object.entries(schema.properties ?? {}).flatMap(([name, node]) => {
    const resolved = node.$ref ? schema.$defs?.[node.$ref.split('/').at(-1)!] : node
    if (node['x-aureus-meta']) return [[name, node] as const]
    return Object.entries(resolved?.properties ?? {}).map(([field, source]) => [`${name}.${field}`, source] as const)
  })
}

export function configFields(data: ConfigData, full = false, platform = false): ConfigField[] {
  const fields = schemaFields(data.schema).flatMap(([key, source]) => {
    const meta = source['x-aureus-meta']
    if (!meta || meta.hidden || (platform
      ? !(['qq', 'qzone'].includes(meta.tab) ||
        (meta.tab === 'heartbeat' && ['scope', 'actions'].includes(meta.group ?? '')))
      : (full && ['qq', 'qzone'].includes(meta.tab)))) return []
    const [section, field] = configPath(key)
    const schema = source.anyOf?.find(variant => variant.type !== 'null') ?? source
    const readonly = Boolean(meta.readonly_reason) || data.readonly.includes(key)
    return [{ key, section, field, title: meta.title, hint: meta.hint, schema, tab: meta.tab,
      group: meta.group ?? '', order: meta.order ?? 100, effect: meta.effect ?? 'restart',
      choiceLabels: meta.choice_labels ?? undefined, readonlyReason: meta.readonly_reason ?? undefined,
      dependsOn: meta.depends_on ?? undefined,
      defaultValue: source.default, source: data.biochemical_sources?.[key],
      original: configSection(data.config, section)[field], readonly,
      canRestore: !readonly && !data.no_default.includes(key) && Object.hasOwn(source, 'default') } satisfies ConfigField & { order: number }]
  })
  return fields.sort((left, right) => left.order - right.order)
}

const imageRead = ['memory.enabled', 'memory.recall_enabled', 'memory.image_recall_enabled']
const imageAuto = [...imageRead, 'memory.heuristic_recall_enabled', 'memory.image_auto_recall_enabled']
const imageSimilar = [...imageRead, 'memory.image_similar_recall_enabled']
const prerequisites: Record<string, string[]> = {
  'memory.image_self_enabled': ['memory.enabled'],
  'memory.image_stickers_enabled': ['memory.enabled'],
  'memory.image_forwards_enabled': ['memory.enabled'],
  'memory.image_local_compensation_enabled': ['memory.enabled'],
  'memory.image_paid_compensation_enabled': ['memory.enabled', 'memory.image_write_enabled',
    'memory.consolidation_enabled', 'memory.consolidation_extract_enabled'],
  'memory.image_recall_enabled': ['memory.enabled'],
  'memory.image_auto_recall_enabled': [...imageRead, 'memory.heuristic_recall_enabled'],
  'memory.image_exact_recall_enabled': imageRead,
  'memory.image_similar_recall_enabled': imageRead,
  'memory.image_text_recall_enabled': imageRead,
  'memory.image_query_tool_enabled': imageRead,
  'memory.image_sticker_auto_enabled': imageAuto,
  'memory.image_replyer_enabled': [...imageAuto, 'memory.image_planner_chars'],
  'memory.image_query_count': imageRead,
  'memory.image_candidate_limit': imageRead,
  'memory.image_result_limit': imageAuto,
  'memory.image_planner_chars': imageAuto,
  'memory.image_replyer_chars': [...imageAuto, 'memory.image_planner_chars'],
  'memory.image_similarity_explicit': imageSimilar,
  'memory.image_similarity_context': imageSimilar,
  'memory.image_similarity_high': imageSimilar,
  'vision.max_images_per_request': ['vision.enabled'],
  'vision.high_detail_images_per_request': ['vision.enabled', 'vision.max_images_per_request'],
  'vision.background_description_limit': ['vision.background_descriptions'],
  'indexing.batch_size': ['indexing.auto_build_enabled'],
  'indexing.interval_seconds': ['indexing.auto_build_enabled'],
  'exploration.enabled': ['interests.enabled'],
  'body.night_tick_interval_seconds': ['body.sleep_enabled'],
  'body.night_start_hour': ['body.sleep_enabled'],
  'body.night_end_hour': ['body.sleep_enabled'],
  'initiative.friend_min_affinity': ['initiative.allow_friends'],
  'initiative.group_answer_window_hours': ['initiative.allow_groups'],
  'initiative.group_silent_minutes': ['initiative.allow_groups'],
  'initiative.group_cooldown_hours': ['initiative.allow_groups'],
  'heartbeat.qq_repeat_text_enabled': ['heartbeat.qq_emoji_play_enabled'],
  'style_guard.rules': ['style_guard.enabled'],
  'style_guard.max_replace_per_rule': ['style_guard.enabled'],
  'style_guard.clean_ai_tropes': ['style_guard.enabled'],
  'style_guard.strip_markdown_in_casual_chat': ['style_guard.enabled'],
  'style_guard.policy_error_patterns': ['style_guard.intercept_model_errors'],
}

export function dependencyKeys(field: ConfigField) {
  return [...new Set([...(field.dependsOn ? [field.dependsOn] : []), ...(prerequisites[field.key] ?? [])])]
}

export function configDependencyReason(
  field: ConfigField, data: ConfigData | undefined, raw: Readonly<Record<string, string | boolean>>,
) {
  if (!data) return undefined
  const reasons: string[] = []
  for (const key of dependencyKeys(field)) {
    const [section, name] = configPath(key)
    const value: unknown = Object.hasOwn(raw, key) ? raw[key] : configSection(data.config, section)[name]
    const title = schemaFields(data.schema).find(([path]) => path === key)?.[1]['x-aureus-meta']?.title ?? key
    if (value === false) reasons.push(`需要先开启「${title}」。`)
    if (value === 0 || value === '0') reasons.push(`需要先将「${title}」设为大于零。`)
  }
  return reasons.join('') || undefined
}

export function configFieldEffect(field: ConfigField) {
  return field.readonly ? '只读' : field.effect === 'live' ? '立即生效' : '重启后生效'
}

export function runningValue(field: ConfigField, pending?: ConfigData['pending_runtime']) {
  return pending && Object.hasOwn(pending, field.key) ? pending[field.key] : field.original
}

export function changeEffect(field: ConfigField | undefined, value: unknown, running: unknown, action: '保存' | '恢复') {
  if (JSON.stringify(value) === JSON.stringify(running)) return action + '后与当前运行值一致'
  return field?.effect === 'live' ? action + '后立即生效' : '重启后生效'
}

export function visibleConfigTabs(fields: readonly ConfigField[]) {
  const known = new Set<string>(configSections.map(([key]) => key))
  const additional = [...new Set(fields.map(field => field.tab))].filter(key => !known.has(key))
  return [...configSections.filter(([key]) => key === '' || fields.some(field => field.tab === key)),
    ...additional.map(key => [key, key, ''] as const)]
}

export function configGroups(fields: readonly ConfigField[], tab: string) {
  const known = tab === 'qq' ? qqGroups : []
  const used = [...new Set(fields.filter(field => field.tab === tab).map(field => field.group))]
  return [...known, ...used.filter(key => !known.some(([group]) => group === key)).map(key =>
    [key, key, ''] as const)].map(([key, title, description]) => ({
      key, title, description, fields: fields.filter(field => field.tab === tab && field.group === key),
    }))
}

export function searchConfig(fields: readonly (ConfigField | typeof fontField)[], search: string, full: boolean) {
  const terms = search.trim().toLowerCase().split(/\s+/).filter(Boolean)
  if (!terms.length) return []
  return fields.flatMap(field => {
    const section = configSections.find(([key]) => key === field.tab)
    const groupKey = 'group' in field ? field.group : ''
    const group = field.tab === 'qq' ? qqGroups.find(([key]) => key === groupKey) : field.tab === 'qzone' ? ['qzone', 'QQ 空间', ''] as const : undefined
    const sectionTitle = section?.[1] ?? field.tab
    const groupTitle = group?.[1] ?? groupKey
    const path = (full ? [sectionTitle, groupTitle] : [groupTitle]).filter(Boolean)
    const text = [field.title, field.hint, settingHints[field.key], field.key, ...path, section?.[2], group?.[2]].join(' ').toLowerCase()
    return terms.every(term => text.includes(term)) ? [{ key: field.key, tab: field.tab,
      title: [field.title, ...path].join(' · '), path }] : []
  })
}

export function parseConfigValue(field: ConfigField, raw: string | boolean): { value?: unknown; error?: string } {
  if (field.readonly) return { error: '该项只能在本机配置文件修改。' }
  if (field.schema.type === 'boolean') return { value: raw === true }
  const text = String(raw).trim()
  if (field.key === 'heartbeat.qq_reaction_allowed_ids') {
    const ids = text.split(/[,，\s]+/).filter(Boolean)
    return ids.some(id => !/^(?:0|[1-9][0-9]{0,9})$/.test(id))
      ? { error: '每个表情 ID 须为 1–10 位数字，不含多余前导零。' } : { value: ids }
  }
  if (field.key === 'chinese_typo.correction_delay_seconds') {
    const match = /^(\d+(?:\.\d+)?)(?:\s*-\s*(\d+(?:\.\d+)?))?$/.exec(text)
    if (!match) return { error: '请填写 0–30 秒内的数字或范围（如 1.5-3）。' }
    const low = Number(match[1])
    const high = match[2] !== undefined ? Number(match[2]) : low
    if (!Number.isFinite(low) || !Number.isFinite(high) || low < 0 || high > 30) {
      return { error: '纠错延迟须在 0–30 秒之间。' }
    }
    if (low > high) return { error: '范围下限不能大于上限（如 1.5-3）。' }
    return { value: match[2] !== undefined ? `${match[1]}-${match[2]}` : match[1] }
  }
  if (!text && field.canRestore && field.defaultValue === null) return { value: null }
  if (field.key === 'speech_rules.active' || field.key === 'qzone.bot_work_directory') return { value: text }
  if (structuredLabels[field.key]) return parseRows(field.key, text)
  if (field.schema.type === 'object') {
    try {
      const value: unknown = JSON.parse(text)
      return value && typeof value === 'object' && !Array.isArray(value) ? { value } : { error: '请填写 JSON 对象。' }
    } catch {
      return { error: '请填写有效的 JSON 对象。' }
    }
  }
  if (field.schema.type === 'array') {
    try {
      const value: unknown = JSON.parse(text)
      return Array.isArray(value) ? { value } : { error: '请填写 JSON 数组。' }
    } catch {
      return { error: '请填写有效的 JSON 数组。' }
    }
  }
  const choices = field.schema.enum ?? (field.schema.const !== undefined ? [field.schema.const] : undefined)
  if (choices) {
    const value = choices.find(choice => String(choice) === raw)
    return value === undefined ? { error: '请选择可用的设置值。' } : { value }
  }
  if (field.schema.type !== 'number' && field.schema.type !== 'integer') {
    if (text) return { value: raw }
    return field.defaultValue === '' ? { value: '' } : { error: '请填写这一项。' }
  }
  if (!text) return { error: '请填写数字。' }
  const value = Number(text)
  const minimum = modes[field.key]?.minimum
  if (minimum && value > 0 && value < minimum) return { error: `请填写 0 或 ${minimum}–${field.schema.maximum}。` }
  const schema = field.schema
  if (!Number.isFinite(value) || (schema.type === 'integer' && !Number.isInteger(value)) ||
      (schema.minimum !== undefined && value < schema.minimum) || (schema.maximum !== undefined && value > schema.maximum) ||
      (schema.exclusiveMinimum !== undefined && value <= schema.exclusiveMinimum) ||
      (schema.exclusiveMaximum !== undefined && value >= schema.exclusiveMaximum)) return { error: '请按字段范围填写有效数字。' }
  return { value }
}

export function nestedChanges(changes: Record<string, unknown>) {
  const result: Record<string, unknown> = {}
  for (const [key, value] of Object.entries(changes)) {
    const [section, field] = configPath(key)
    if (section) result[section] = { ...configSection(result, section), [field]: value }
    else result[field] = value
  }
  return result
}

export function changeConfigValue(config: ConfigData['config'], field: ConfigField, value: unknown) {
  return field.section ? { ...config, [field.section]: { ...configSection(config, field.section), [field.field]: value } }
    : { ...config, [field.field]: value }
}

export function configDisplayValue(field: ConfigField, value: unknown): string {
  if (value == null) return '未指定'
  if (value === '') return '空白'
  if (typeof value === 'boolean') return value ? '开启' : '关闭'
  return field.choiceLabels?.[String(value)] ?? (typeof value === 'object' ? JSON.stringify(value) : String(value))
}

export function configReceipt(action: string, changed: boolean, restart: boolean, removed?: number | null): string {
  if (removed != null) {
    const receipt = changed ? action + '。备忘录上限已生效。' : '设置没有变化。'
    return receipt + `已删除 ${removed} 条备忘录。` + (restart ? '其余有差异的设置重启后生效。' : '')
  }
  if (!changed) return '设置没有变化。'
  return action + (restart ? '。仍有差异的设置重启后生效。' : '，已生效。')
}
