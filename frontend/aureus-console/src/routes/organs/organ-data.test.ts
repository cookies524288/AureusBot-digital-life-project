import { readFileSync } from 'node:fs'
import { afterEach, expect, test, vi } from 'vitest'
import { allowedEfforts, availableModels, bindingState, chatOrgan, routeStatus, embeddingOrgan,
  missingBindings, moveBinding, orderedBindings, organConnections, organNames, readIndex, readTools } from './organ-data'
import { flowCable } from '../../ui/FlowBoard'
import type { Model, ModelsConfig, ModelsView, Provider } from '../models/models-data'

afterEach(() => vi.unstubAllGlobals())

const provider: Provider = { name: 'fixture', protocol: 'openai', base_url: null, api_key_env: null, api_key_ref: null,
  timeout_seconds: 30, max_retry: 0 }
const model = (name: string, kind: Model['kind'], reasoning_levels: string[] = []): Model => ({ name, provider: 'fixture',
  identifier: name, kind, vision: kind === 'llm', enabled: true, price_in: null, price_out: null, price_cache_in: null,
  price_periods: [], temperature: null, max_tokens: null, reasoning_levels, web_search: false, extra_params: {} })
const config: ModelsConfig = { config_version: 1, providers: [provider], models: [model('chat', 'llm', ['low', 'medium']),
  model('vectors', 'embedding')], organs: { planner: { models: ['chat', 'deleted'], strategy: 'sequential', temperature: null,
    max_tokens: null, reasoning_effort: 'max' } }, circuit_breaker: { enabled: true, failure_threshold: 3, cooldown_seconds: 60 } }
const view = { config, eligible_models: { planner: ['chat'], text_embedding: ['vectors'], reranker: ['ranker'] }, builtin_organs: ['planner', 'text_embedding'], planner_organ: 'planner',
  defaults: { organs: { temperature: 0.3 } }, choices: { reasoning_levels: ['default', 'low', 'medium', 'high'],
    reasoning_off: { openai: { hostname: 'api.openai.com', identifiers: [] } } } } as unknown as ModelsView

const organStyles = readFileSync(new URL('../../ui/flow-board.css', import.meta.url), 'utf8')

test('organ cards include only saved, builtin and configured planner names', () => {
  expect(organNames(view)).toEqual(['planner', 'text_embedding'])
})

test('compatibility search retains broken model references and offers only unused models', () => {
  const organ = config.organs.planner
  expect(missingBindings(config, organ)).toEqual(['deleted'])
  expect(availableModels(view, 'text_embedding', { ...organ, models: [] })[0].models.map(item => item.name)).toEqual(['vectors'])
  expect(availableModels(view, 'planner', organ).flatMap(group => group.models)).toEqual([])
})

test('ordered bindings preserve identities and retain duplicate or missing references', () => {
  const organ = { ...config.organs.planner, models: ['chat', 'deleted', 'chat'] }
  const before = orderedBindings(view, 'planner', organ)
  expect(new Set(before.map(item => item.id)).size).toBe(3)
  expect(before[1].problem).toBe('模型不存在')
  expect(orderedBindings(view, 'planner', { ...organ, models: moveBinding(organ.models, 1, 0) }))
    .toEqual([before[1], before[0], before[2]])
})

test('thinking level is the enabled bindings intersection and optional embedding is explicit', () => {
  expect(allowedEfforts(view, config.organs.planner, 'planner')).toEqual(['low', 'medium'])
  expect(embeddingOrgan('text_embedding')).toBe(true)
  expect(embeddingOrgan('planner')).toBe(false)
})

test('moves ordered bindings without modifying their original and ignores invalid edges', () => {
  expect(moveBinding(['a', 'b', 'c'], 2, 0)).toEqual(['c', 'a', 'b'])
  expect(moveBinding(['a'], -1, 0)).toEqual(['a'])
  expect(organConnections([{ source: 'planner', target: null, kind: 'call', label: 'dispatch' },
    { source: 'bad', target: null, kind: 'other', label: 'bad' }])).toEqual([
    { source: 'planner', target: null, kind: 'call', label: 'dispatch' },
  ])
})

test('logical cables are deterministic geometry and distinguish a self route', () => {
  const core = { center: [100, 200] as const, radius: [42, 42] as const }
  const radius = [72, 28] as const
  expect(flowCable([100, 80], [200, 160], radius, radius, false, core, false, 150)).toMatch(/^M .* C .*$/)
  expect(flowCable([100, 80], [100, 80], radius, radius, false, core, true, 150)).toBe('M 172 75 C 214 48 217 114 172 85')
})

test('index progress and planner tools use same-origin API paths and abort signals', async () => {
  const paths: string[] = []
  vi.stubGlobal('fetch', async (input: RequestInfo | URL, init?: RequestInit) => {
    paths.push(String(input))
    expect(init?.signal).toBeInstanceOf(AbortSignal)
    return Response.json(paths.at(-1)?.includes('planner-tools') ? { tools: [] } : { items: [] })
  })
  const controller = new AbortController()
  await expect(readIndex('text_embedding', controller.signal)).resolves.toEqual({ items: [] })
  await expect(readTools('planner', controller.signal)).resolves.toEqual({ tools: [] })
  expect(paths).toEqual(['/api/organs/text_embedding/index-progress', '/api/organs/planner/planner-tools'])
})

test('reranker bindings offer ranking models only', () => {
  const rankingView = { ...view, config: { ...config, models: [...config.models, model('ranker', 'reranker')] } }
  const empty = { ...config.organs.planner, models: [] }
  expect(availableModels(rankingView, 'reranker', empty).flatMap(group => group.models).map(item => item.name)).toEqual(['ranker'])
  expect(availableModels(rankingView, 'planner', empty).flatMap(group => group.models).map(item => item.name)).toEqual(['chat'])
})


test('器官连接板使用统一的贴图和切片材质槽位', () => {
  expect(organStyles).toContain('border-image: var(--mat-organ-tile-image) var(--mat-organ-tile-slice)')
  expect(organStyles).not.toContain('@keyframes')
})

test('picker and status agree on retained but locally ineligible bindings', () => {
  const off = { ...model('off', 'llm'), enabled: false }
  const source = { ...view, config: { ...config, models: [...config.models, off] } }
  const organ = { ...config.organs.planner, models: ['off', 'gone', 'vectors'] }
  expect(bindingState(source, 'planner', 'off')).toBe('已停用')
  expect(bindingState(source, 'planner', 'gone')).toBe('模型不存在')
  expect(bindingState(source, 'planner', 'vectors')).toBe('能力或协议不匹配')
  expect(routeStatus(source, 'planner', organ)).toBe('无可用路线')
  expect(routeStatus(source, 'planner', { ...organ, models: [...organ.models, 'chat'] })).toBe('部分路线可用')
  expect(availableModels(source, 'planner', { ...organ, models: [] }).flatMap(group => group.models.map(row => row.name))).toEqual(['chat'])
  const lost = { ...source, eligible_models: { planner: [] } }
  expect(availableModels(lost, 'planner', organ)).toEqual([])
  expect(['voice', 'text_embedding', 'image_embedding', 'reranker'].map(chatOrgan)).toEqual([false, false, false, false])
  expect(chatOrgan('vlm')).toBe(true)
})
