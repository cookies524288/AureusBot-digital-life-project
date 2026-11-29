import { queryOptions } from '@tanstack/react-query'

import { apiData } from '../../../lib/api'
import { qqFields } from './fields'

export interface SchemaNode {
  $ref?: string; properties?: Record<string, SchemaNode>; $defs?: Record<string, SchemaNode>
  type?: string; anyOf?: SchemaNode[]; enum?: (string | number)[]; const?: string | number
  minimum?: number; maximum?: number; exclusiveMinimum?: number; exclusiveMaximum?: number
  default?: unknown
}

export interface ConfigData {
  exists: boolean; config: Record<string, Record<string, unknown>>; schema: SchemaNode
  readonly: string[]; password_sections: string[]; no_default: string[]; chat_meme_glossary_count?: number
}

export interface ConfigField {
  key: string; section: string; field: string; title: string; hint: string
  schema: SchemaNode; nullable: boolean; original: unknown; readonly: boolean; canRestore: boolean
}

export const configKey = ['inbox', 'qq-settings', 'config'] as const
export const challengeKey = ['inbox', 'qq-settings', 'challenge'] as const
export const configOptions = queryOptions({ queryKey: configKey,
  queryFn: ({ signal }) => apiData<ConfigData>('/api/config', { signal }), staleTime: 30_000 })

export function configFields(data: ConfigData): ConfigField[] {
  return Object.entries(qqFields).flatMap(([key, [title, hint]]) => {
    const [section, field] = key.split('.')
    const node = data.schema.properties?.[section]
    const properties = (node?.$ref ? data.schema.$defs?.[node.$ref.split('/').at(-1)!] : node)?.properties
    const source = properties?.[field]
    if (!source) return []
    const variants = source.anyOf ?? [source]
    const schema = variants.find(variant => variant.type !== 'null') ?? source
    return [{ key, section, field, title, hint, schema, nullable: variants.some(variant => variant.type === 'null'),
      original: data.config[section]?.[field], readonly: data.readonly.includes(key),
      canRestore: !data.readonly.includes(key) && !data.no_default.includes(key) && Object.hasOwn(source, 'default') }]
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
  if (field.schema.type !== 'number' && field.schema.type !== 'integer') return { value: text || field.original }
  if (!text) return field.nullable ? { value: field.original } : { error: '请填写数字。' }
  const value = Number(text)
  const schema = field.schema
  if (!Number.isFinite(value) || (schema.type === 'integer' && !Number.isInteger(value)) ||
      (schema.minimum !== undefined && value < schema.minimum) || (schema.maximum !== undefined && value > schema.maximum) ||
      (schema.exclusiveMinimum !== undefined && value <= schema.exclusiveMinimum) ||
      (schema.exclusiveMaximum !== undefined && value >= schema.exclusiveMaximum)) return { error: '请按字段范围填写有效数字。' }
  return { value }
}

export function nestedChanges(changes: Record<string, unknown>) {
  const result: Record<string, Record<string, unknown>> = {}
  for (const [key, value] of Object.entries(changes)) {
    const [section, field] = key.split('.')
    ;(result[section] ??= {})[field] = value
  }
  return result
}
