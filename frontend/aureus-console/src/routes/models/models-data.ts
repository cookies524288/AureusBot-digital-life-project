import { queryOptions, type QueryClient } from '@tanstack/react-query'

import { apiData, jsonPost } from '../../lib/api'
import { getAuth } from '../../lib/auth'
import type { KeyEntry } from '../keys/keys-data'

export type Protocol = 'openai' | 'openai_responses' | 'anthropic' | 'gemini'
export type ModelKind = 'llm' | 'embedding' | 'image_embedding' | 'transcription' | 'reranker'
export interface Provider {
  name: string; protocol: Protocol; base_url: string | null; api_key_env: string | null; api_key_ref: string | null
  timeout_seconds: number; max_retry: number; first_token_timeout_seconds?: number
}
export interface PricePeriod { start: string; end: string; price_in: number; price_out: number; price_cache_in: number }
export interface Model {
  name: string; identifier: string; provider: string; kind: ModelKind; vision: boolean; enabled: boolean
  price_in: number | null; price_out: number | null; price_cache_in: number | null; price_periods: PricePeriod[]
  temperature: number | null; max_tokens: number | null; reasoning_levels: string[]; web_search: boolean
  send_temperature?: boolean; force_stream?: boolean
  context_window_tokens?: number | null
  extra_params: Record<string, unknown>
}
export interface Organ { models: string[]; strategy: 'sequential'; temperature: number | null; max_tokens: number | null; reasoning_effort: string | null }
export interface ModelsConfig {
  config_version: number; providers: Provider[]; models: Model[]; organs: Record<string, Organ>
  circuit_breaker: { enabled: boolean; failure_threshold: number; cooldown_seconds: number }
}
export interface ModelsView {
  exists: boolean; config: ModelsConfig; defaults: { providers: Partial<Provider>; models: Partial<Model>; organs: Partial<Organ> }
  choices: { protocols: Protocol[]; kinds: ModelKind[]; strategies: string[]; reasoning_levels: string[]
    reasoning_off: Record<Protocol, { hostname: string; identifiers: string[] }> }
  key_entries: KeyEntry[]; key_status: Record<string, boolean>; warnings: string[]; builtin_organs: string[]
  organ_connections: unknown; planner_organ?: string
  probe_capabilities: Record<string, string[]>
  eligible_models: Record<string, string[]>; applied_organs?: string[]; applied_vision_organs?: string[]
  detected_context_windows?: Record<string, number>
  applied_planner_context?: { target: number; limit: number | null }
  local_expression_embedding?: boolean; language_curation_enabled?: boolean; expression_rerank_enabled?: boolean
}
export type Rename = ['providers' | 'models', string, string]
export type ModelsEdit = (current: ModelsConfig, registered?: Pick<ModelsView, 'builtin_organs' | 'defaults'>) => { config: ModelsConfig; rename?: Rename }
interface WriteReply { ok: true; changed: boolean; restart_required: boolean; warnings: string[] }
export const modelsKey = ['models', 'config'] as const
export const modelsOptions = queryOptions({ queryKey: modelsKey, queryFn: ({ signal }) =>
  apiData<ModelsView>('/api/models', { signal }) })

export const sameModelsValue = (left: unknown, right: unknown) => JSON.stringify(left) === JSON.stringify(right)

export class ModelsConflict extends Error {
  constructor(message = '模型配置已变化。草稿未保存，请核对最新配置后再试。') { super(message) }
}

export class ModelsReadbackError extends Error {
  constructor(cause: unknown, readonly reply: WriteReply) {
    super('写入已收到回执，但重新读取失败。请先重新读取，不要重复提交。', { cause })
  }
}

interface Lane { queued: number; last: Promise<unknown>; expected: ModelsConfig; blocked: boolean; session: ReturnType<typeof getAuth> }
const lanes = new WeakMap<QueryClient, Lane>()

export function queueModelsEdit(client: QueryClient, base: ModelsConfig, edit: ModelsEdit) {
  const session = getAuth()
  let lane = lanes.get(client)
  if (!lane || lane.queued === 0 || lane.session !== session) {
    lane = { queued: 0, last: Promise.resolve(), expected: base, blocked: false, session }
    lanes.set(client, lane)
  }
  const current = lane
  current.queued++
  const checkSession = () => { if (getAuth() !== session || session.mode !== 'ready') throw new ModelsConflict('登录状态已改变，请重新打开编辑器。') }
  const reread = async () => {
    await client.cancelQueries({ queryKey: modelsKey, exact: true })
    checkSession()
    return client.fetchQuery({ ...modelsOptions, staleTime: 0 })
  }
  const write = current.last.then(async () => {
    try {
      checkSession()
      if (current.blocked) throw new ModelsConflict('之前的保存未完成，本次没有写入。请核对后重新操作。')
      const fresh = await reread()
      checkSession()
      if (!sameModelsValue(fresh.config, current.expected)) throw new ModelsConflict()
      const { config, rename } = edit(structuredClone(fresh.config), fresh)
      const reply = await apiData<WriteReply>('/api/models', { ...jsonPost({ config, rename, expected_config: fresh.config }), method: 'PUT' })
      checkSession()
      try {
        const next = await reread()
        checkSession()
        current.expected = next.config
        return { reply, data: next }
      } catch (error) {
        throw new ModelsReadbackError(error, reply)
      }
    } catch (error) {
      current.blocked = true
      throw error
    } finally {
      current.queued--
    }
  })
  current.last = write.catch(() => undefined)
  return write
}

export function saveProvider(before: Provider | undefined, provider: Provider): ModelsEdit {
  return config => {
    if (config.providers.some(item => item.name === provider.name && item.name !== before?.name)) throw new ModelsConflict('厂商名称已存在。')
    if (!before) config.providers.push(provider)
    else {
      const index = config.providers.findIndex(item => item.name === before.name)
      if (index < 0 || !sameModelsValue(config.providers[index], before)) throw new ModelsConflict()
      config.providers[index] = provider
      if (before.name !== provider.name) {
        config.models = config.models.map(model => model.provider === before.name ? { ...model, provider: provider.name } : model)
        return { config, rename: ['providers', before.name, provider.name] }
      }
    }
    return { config }
  }
}

export function saveModel(before: Model | undefined, model: Model): ModelsEdit {
  return config => {
    if (!config.providers.some(item => item.name === model.provider)) throw new ModelsConflict('厂商已不存在。')
    if (config.models.some(item => item.name === model.name && item.name !== before?.name)) throw new ModelsConflict('模型名称已存在。')
    if (!before) config.models.push(model)
    else {
      const index = config.models.findIndex(item => item.name === before.name)
      if (index < 0 || !sameModelsValue(config.models[index], before)) throw new ModelsConflict()
      config.models[index] = model
      if (before.name !== model.name) {
        for (const organ of Object.values(config.organs)) organ.models = organ.models.map(name => name === before.name ? model.name : name)
        return { config, rename: ['models', before.name, model.name] }
      }
    }
    return { config }
  }
}

export function removeModelEntry(section: 'providers' | 'models', before: Provider | Model): ModelsEdit {
  return config => {
    const saved = config[section].find(entry => entry.name === before.name)
    if (!sameModelsValue(saved, before)) throw new ModelsConflict()
    if (section === 'providers') {
      config.providers = config.providers.filter(entry => entry.name !== before.name)
      config.models = config.models.filter(entry => entry.provider !== before.name)
    } else config.models = config.models.filter(entry => entry.name !== before.name)
    return { config }
  }
}

export function bindOrgan(name: string, change: (organ: Organ) => Organ, before?: Organ): ModelsEdit {
  return (config, registered) => {
    const current = Object.hasOwn(config.organs, name) ? config.organs[name] : undefined
    if (!current && !registered?.builtin_organs.includes(name)) throw new ModelsConflict('找不到要绑定的器官。')
    const defaults = registered?.defaults.organs
    const organ: Organ = current ?? { models: [], strategy: 'sequential', temperature: null, max_tokens: null, reasoning_effort: null, ...defaults }
    // A background refresh may have replaced the page data while the drawer was open.
    if (before && !sameModelsValue(before, organ)) throw new ModelsConflict()
    config.organs[name] = change(organ)
    return { config }
  }
}
