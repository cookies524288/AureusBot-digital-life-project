import { typedGet, type EndpointResponse } from '../../lib/typed-api'
import type { Model, ModelsConfig, ModelsView, Organ } from '../models/models-data'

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

export function bindingState(view: Pick<ModelsView, 'eligible_models' | 'config'>, name: string, model: string) {
  const bound = view.config.models.find(item => item.name === model)
  if (!bound) return '模型不存在'
  if (!bound.enabled) return '已停用'
  return view.eligible_models[name]?.includes(model) ? '' : '能力或协议不匹配'
}

export function routeStatus(view: ModelsView, name: string, organ: Organ) {
  const count = organ.models.filter(model => !bindingState(view, name, model)).length
  if (!organ.models.length) return '未配置模型'
  if (!count) return '无可用路线'
  return count === organ.models.length ? '本地可用' : '部分路线可用'
}

export const chatOrgan = (name: string) => !embeddingOrgan(name) && name !== 'voice' && name !== 'reranker'

export function orderedBindings(view: ModelsView, name: string, organ: Organ) {
  // An imported configuration can already contain repeated references.
  const counts = new Map<string, number>()
  return organ.models.map(label => {
    const occurrence = counts.get(label) ?? 0
    counts.set(label, occurrence + 1)
    return { id: occurrence + ':' + label, label, problem: bindingState(view, name, label) }
  })
}

export function availableModels(view: ModelsView, name: string, organ: Organ) {
  const eligible = new Set(view.eligible_models[name])
  const used = new Set(organ.models)
  const groups = new Map(view.config.providers.map(({ name }) => [name, [] as Model[]]))
  for (const model of view.config.models) {
    if (model.enabled && eligible.has(model.name) && !used.has(model.name)) groups.get(model.provider)?.push(model)
  }
  return [...groups].flatMap(([provider, models]) => models.length ? [{ provider, models }] : [])
}

function supportsOff(view: ModelsView, model: Model) {
  const provider = view.config.providers.find(item => item.name === model.provider)
  const verified = provider && view.choices.reasoning_off[provider.protocol]
  if (!verified || !verified.identifiers.includes(model.identifier)) return false
  if (!provider.base_url) return true
  try { return new URL(provider.base_url).origin === `https://${verified.hostname}` } catch { return false }
}

export function allowedEfforts(view: ModelsView, organ: Organ, name: string) {
  const enabled = view.config.models.filter(model => organ.models.includes(model.name) && !bindingState(view, name, model.name))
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

export type IndexItem = EndpointResponse<'GET /api/organs/{organ}/index-progress'>['items'][number]
export type PlannerTool = EndpointResponse<'GET /api/organs/{organ}/planner-tools'>['tools'][number]

export function readIndex(organ: string, signal: AbortSignal) {
  return typedGet('/api/organs/{organ}/index-progress', { signal, path: { organ } })
}

export function readTools(organ: string, signal: AbortSignal) {
  return typedGet('/api/organs/{organ}/planner-tools', { signal, path: { organ } })
}
