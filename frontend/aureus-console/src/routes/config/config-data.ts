import { queryOptions } from '@tanstack/react-query'

import { ApiError, apiData } from '../../lib/api'
import { configSections, runtimeFields } from './fields'
import { qqFields, qqGroup, qqGroups } from './qq-fields'

export interface SchemaNode {
  $ref?: string; properties?: Record<string, SchemaNode>; $defs?: Record<string, SchemaNode>
  type?: string; anyOf?: SchemaNode[]; enum?: (string | number)[]; const?: string | number
  minimum?: number; maximum?: number; exclusiveMinimum?: number; exclusiveMaximum?: number
  default?: unknown
}

export interface ConfigData {
  exists: boolean; config: Record<string, unknown>; schema: SchemaNode
  readonly: string[]; password_sections: string[]; no_default: string[]; chat_meme_glossary_count?: number
  biochemical_sources?: Record<string, string>
}

export interface ConfigField {
  key: string; section: string; field: string; title: string; hint: string
  schema: SchemaNode; original: unknown; readonly: boolean; canRestore: boolean
  tab: string; source?: string; defaultValue: unknown
}

export const configKey = ['config', 'runtime'] as const
export const challengeKey = ['config', 'qq-challenge'] as const
export const configOptions = queryOptions({ queryKey: configKey,
  queryFn: ({ signal }) => apiData<ConfigData>('/api/config', { signal }), staleTime: 30_000 })

export const fontField = { key: 'aureus-font', tab: '', title: '界面字体', hint: '选择这台浏览器显示 Aureus 时使用的字体，切换后立即生效。' }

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

export function configFields(data: ConfigData, full = false): ConfigField[] {
  return Object.entries(full ? { ...runtimeFields, ...qqFields } : qqFields).flatMap(([key, [title, hint]]) => {
    const [section, field] = configPath(key)
    const node = section ? data.schema.properties?.[section] : data.schema
    const source = (node?.$ref ? data.schema.$defs?.[node.$ref.split('/').at(-1)!] : node)?.properties?.[field]
    if (!source) return []
    const variants = source.anyOf ?? [source]
    const schema = variants.find(variant => variant.type !== 'null') ?? source
    const tab = Object.hasOwn(qqFields, key) || key.startsWith('heartbeat.qq_emoji_') || key.startsWith('heartbeat.qq_reaction_') ? 'qq' : section
    return [{ key, section, field, title, hint, schema, tab, defaultValue: source.default,
      source: data.biochemical_sources?.[key], original: configSection(data.config, section)[field], readonly: data.readonly.includes(key),
      canRestore: !data.readonly.includes(key) && !data.no_default.includes(key) && Object.hasOwn(source, 'default') }]
  })
}

export function searchConfig(fields: readonly (ConfigField | typeof fontField)[], search: string, full: boolean) {
  const terms = search.trim().toLowerCase().split(/\s+/).filter(Boolean)
  if (!terms.length) return []
  return fields.flatMap(field => {
    const section = configSections.find(([key]) => key === field.tab)
    const group = field.tab === 'qq' ? qqGroups.find(([key]) => key === qqGroup(field.key)) : undefined
    const title = full ? [section?.[1], group?.[1]].filter(Boolean).join(' · ') : group?.[1]
    const text = [field.title, field.hint, field.key, section?.[1], section?.[2], group?.[1], group?.[2]].join(' ').toLowerCase()
    return terms.every(term => text.includes(term)) ? [{ key: field.key, tab: field.tab, title: `${field.title} · ${title}` }] : []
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
  if (field.key === 'speech_rules.active' || field.key === 'qzone.bot_work_directory') return { value: text }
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
  if (field.schema.type !== 'number' && field.schema.type !== 'integer') return { value: text ? raw : field.original }
  if (!text) return field.original == null ? { value: field.original } : { error: '请填写数字。' }
  const value = Number(text)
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
