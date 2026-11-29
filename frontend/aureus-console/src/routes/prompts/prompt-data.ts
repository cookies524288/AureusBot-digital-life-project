import { ApiError, apiData, jsonPost } from '../../lib/api'

export interface PromptTemplate {
  key: string
  label: string
  source: string
  variables: string[]
  customized: boolean
  editable: boolean
}

export interface PromptCatalog {
  organs: Record<string, string[]>
  templates: PromptTemplate[]
}

type PreviewPart = { type: 'image'; label: string } | { type: 'text'; text: string }
export interface PreviewScene {
  id: string
  label: string
  note: string
  messages: { role: string; content: string | PreviewPart[] }[]
}

export const catalogKey = ['prompts', 'catalog'] as const
export const readCatalog = (signal: AbortSignal) => apiData<PromptCatalog>('/api/prompts', { signal })
export const readPreview = (organ: string, signal: AbortSignal) =>
  apiData<{ scenes: PreviewScene[] }>(`/api/organs/${encodeURIComponent(organ)}/prompt-preview`, { signal })

export function filterTemplates(catalog: PromptCatalog, organ: string, search: string) {
  const term = search.trim().toLowerCase()
  const keys = organ ? new Set(catalog.organs[organ]) : undefined
  return catalog.templates.filter(template => (!keys || keys.has(template.key)) &&
    [template.label, template.key, ...template.variables].some(value => value.toLowerCase().includes(term)))
}

export function selectTemplate(catalog: PromptCatalog, key: string) {
  return catalog.templates.find(template => template.key === key) ?? catalog.templates[0]
}

export async function writeTemplate(template: PromptTemplate, source: string | null) {
  const path = `/api/prompts/${encodeURIComponent(template.key)}`
  const receipt = await apiData<PromptTemplate>(path, source === null ? { method: 'DELETE' }
    : { ...jsonPost({ source }), method: 'PUT' })
  if (receipt.key !== template.key || typeof receipt.source !== 'string' || receipt.customized !== (source !== null)) {
    throw new Error('未能确认提示词写入结果，请重新读取目录，不要重复提交。')
  }
}

export const denied = (error: unknown) => error instanceof ApiError && (error.status === 403 || error.status === 401)
export const errorText = (error: unknown) => error instanceof Error ? error.message : '提示词请求失败。'
