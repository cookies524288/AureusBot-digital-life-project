import { apiData } from '../../lib/api'
import type { Model, ModelsConfig, ModelsView, Organ, Provider } from '../models/models-data'

export interface OrganConnection { source: string | null; target: string | null; kind: 'call' | 'return' | 'relay'; label: string }

export function organConnections(value: unknown): OrganConnection[] {
  if (!Array.isArray(value)) return []
  return value.filter((edge): edge is OrganConnection => edge &&
    (edge.source === null || typeof edge.source === 'string') && (edge.target === null || typeof edge.target === 'string') &&
    ['call', 'return', 'relay'].includes(edge.kind) && typeof edge.label === 'string')
}

export const reasoningLabels: Record<string, string> = { none: '关闭', minimal: '极简', low: '低',
  medium: '中', high: '高', xhigh: '极高', max: '最高' }

export function asOrgan(view: ModelsView, name: string): Organ {
  return Object.hasOwn(view.config.organs, name) ? view.config.organs[name]
    : { models: [], strategy: 'sequential', temperature: null, max_tokens: null, reasoning_effort: null, ...view.defaults.organs }
}

export const organNames = (view: ModelsView) => [...new Set([
  ...view.builtin_organs, ...Object.keys(view.config.organs), ...(view.planner_organ ? [view.planner_organ] : []),
])]

export function missingBindings(config: ModelsConfig, organ: Organ) {
  return organ.models.filter(name => !config.models.some(model => model.name === name))
}

export function compatible(name: string, model: Model, provider: Provider) {
  if (name === 'vlm') return model.kind === 'llm' && model.vision
  if (name === 'voice') return model.kind === 'transcription' && ['openai', 'openai_responses'].includes(provider.protocol)
  if (name === 'reranker') return model.kind === 'reranker'
  if (name === 'text_embedding') return model.kind === 'embedding'
  if (name === 'image_embedding') return model.kind === 'image_embedding'
  return model.kind === 'llm'
}

export function availableModels(view: ModelsView, name: string, organ: Organ, search: string) {
  const term = search.trim().toLowerCase()
  return view.config.providers.flatMap(provider => {
    const models = view.config.models.filter(model => model.provider === provider.name && compatible(name, model, provider) &&
      !organ.models.includes(model.name) && [provider.name, model.name].some(value => value.toLowerCase().includes(term)))
    return models.length ? [{ provider: provider.name, models }] : []
  })
}

function supportsOff(view: ModelsView, model: Model) {
  const provider = view.config.providers.find(item => item.name === model.provider)
  const verified = provider && view.choices.reasoning_off[provider.protocol]
  if (!verified || !verified.identifiers.includes(model.identifier)) return false
  if (!provider.base_url) return true
  try { return new URL(provider.base_url).origin === `https://${verified.hostname}` } catch { return false }
}

export function allowedEfforts(view: ModelsView, organ: Organ) {
  const enabled = view.config.models.filter(model => organ.models.includes(model.name) && model.enabled !== false)
  return enabled.length ? view.choices.reasoning_levels.filter(level => level !== 'default' &&
    enabled.every(model => model.reasoning_levels.includes(level) && (level !== 'none' || supportsOff(view, model)))) : []
}

export function moveBinding(models: string[], from: number, to: number) {
  if (from === to || from < 0 || from >= models.length || to < 0 || to >= models.length) return models
  const next = [...models]
  const [model] = next.splice(from, 1)
  next.splice(to, 0, model)
  return next
}

export function embeddingOrgan(name: string) {
  return name === 'text_embedding' || name === 'image_embedding'
}

export interface IndexItem {
  kind: 'expression' | 'images' | 'emoji_cache' | 'memory_rerank'
  state: 'disabled' | 'no_model' | 'unavailable' | 'on_demand' | 'empty' | 'missing' | 'partial' | 'complete'
  route: number | null; established: number | null; eligible: number | null
}

export function readIndex(organ: string, signal: AbortSignal) {
  return apiData<{ items: IndexItem[] }>(`/api/organs/${encodeURIComponent(organ)}/index-progress`, { signal })
}

export interface PlannerTool { name: string; description: string; parameters: {
  properties?: Record<string, { description?: string }>; required?: string[]
} }

export function readTools(organ: string, signal: AbortSignal) {
  return apiData<{ tools: PlannerTool[] }>(`/api/organs/${encodeURIComponent(organ)}/planner-tools`, { signal })
}
