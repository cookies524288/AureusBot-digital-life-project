import { QueryClient } from '@tanstack/react-query'
import { afterEach, expect, test, vi } from 'vitest'
import { bindOrgan, ModelsConflict, ModelsReadbackError, modelsKey, queueModelsEdit, removeModelEntry, saveModel, saveProvider,
  type Model, type ModelsConfig, type Provider } from './models-data'

import { affectedRoutes, removalMessage, routeParameters } from './route-impact'
import { failedChecks } from './probes'

vi.mock('../../lib/auth', () => {
  const session = { mode: 'ready' }
  return { getAuth: () => session }
})
afterEach(() => vi.unstubAllGlobals())

const provider: Provider = { name: 'fixture', protocol: 'openai', base_url: null, api_key_env: null, api_key_ref: null, timeout_seconds: 60, max_retry: 0 }
const model: Model = { name: 'before', provider: 'fixture', identifier: 'synthetic', kind: 'llm', vision: false, enabled: true, price_in: null,
  price_out: null, price_cache_in: null, price_periods: [], temperature: null, max_tokens: null, reasoning_levels: [], web_search: false, extra_params: {} }
const base: ModelsConfig = { config_version: 1, providers: [provider], models: [model], organs: {
  fixture: { models: ['before'], strategy: 'sequential', temperature: null, max_tokens: null, reasoning_effort: null },
}, circuit_breaker: { enabled: true, failure_threshold: 3, cooldown_seconds: 60 } }

function controlled(config = base) {
  let disk = structuredClone(config)
  let denyReads = false
  const puts: { draft: ModelsConfig; reply: (status?: number) => void }[] = []
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  vi.stubGlobal('fetch', vi.fn((_path, options: RequestInit) => {
    if (options.method !== 'PUT') return Promise.resolve(denyReads ? Response.json({}, { status: 500 }) : Response.json({
      config: disk, builtin_organs: ['planner'], defaults: { organs: { temperature: 0.2 } },
    }))
    const { config } = JSON.parse(String(options.body)) as { config: ModelsConfig }
    return new Promise<Response>(resolve => puts.push({ draft: config, reply: (status = 200) => {
      if (status === 200) disk = config
      resolve(Response.json({ ok: status === 200, changed: true, restart_required: false, warnings: [] }, { status }))
    } }))
  }))
  return { client, puts, changeDisk: (next: ModelsConfig) => { disk = next }, failRead: () => { denyReads = true } }
}

test('两个器官编辑按各自回执顺序累积，后一次不会覆盖前一次', async () => {
  const { client, puts } = controlled()
  const first = queueModelsEdit(client, base, bindOrgan('fixture', organ => ({ ...organ, temperature: 0.6 })))
  const second = queueModelsEdit(client, base, bindOrgan('fixture', organ => ({ ...organ, models: ['before', 'second'] })))
  await vi.waitFor(() => expect(puts).toHaveLength(1))
  puts[0].reply()
  await first
  await vi.waitFor(() => expect(puts).toHaveLength(2))
  expect(puts[1].draft.organs.fixture).toMatchObject({ temperature: 0.6, models: ['before', 'second'] })
  puts[1].reply()
  await second
  expect(client.getQueryData(modelsKey)).toMatchObject({ config: puts[1].draft })
  client.clear()
})

test('外部修改拒绝覆盖，写后读回失败有回执并停止等待中的后续写入', async () => {
  const { client, puts, changeDisk, failRead } = controlled()
  const edit = bindOrgan('fixture', organ => ({ ...organ, max_tokens: 40 }))
  changeDisk({ ...base, config_version: 2 })
  await expect(queueModelsEdit(client, base, edit)).rejects.toBeInstanceOf(ModelsConflict)
  expect(puts).toHaveLength(0)
  changeDisk(base)
  const first = expect(queueModelsEdit(client, base, edit)).rejects.toBeInstanceOf(ModelsReadbackError)
  const second = expect(queueModelsEdit(client, base, edit)).rejects.toBeInstanceOf(ModelsConflict)
  await vi.waitFor(() => expect(puts).toHaveLength(1))
  failRead()
  puts[0].reply()
  await Promise.all([first, second])
  expect(puts).toHaveLength(1)
  client.clear()
})

test('重命名保留引用顺序，删除不会悄悄改绑，旧首包缺省不变', () => {
  const updated = saveProvider(provider, { ...provider, name: 'renamed' })(structuredClone(base))
  expect(updated.rename).toEqual(['providers', 'fixture', 'renamed'])
  expect(updated.config.providers[0]).not.toHaveProperty('first_token_timeout_seconds')
  const renamed = saveModel(updated.config.models[0], { ...updated.config.models[0], name: 'after' })(updated.config)
  expect(renamed.rename).toEqual(['models', 'before', 'after'])
  expect(renamed.config.organs.fixture.models).toEqual(['after'])
  const removed = removeModelEntry('providers', updated.config.providers[0])(renamed.config)
  expect(removed.config.models).toEqual([])
  expect(removed.config.organs.fixture.models).toEqual(['after'])
})

test('空映射可按服务端默认值首次绑定已注册器官，任意拼写不可新建', async () => {
  const empty = { ...base, organs: {} }
  const { client, puts } = controlled(empty)
  await expect(queueModelsEdit(client, empty, bindOrgan('planer', organ => organ))).rejects.toBeInstanceOf(ModelsConflict)
  expect(puts).toHaveLength(0)
  const first = queueModelsEdit(client, empty, bindOrgan('planner', organ => ({ ...organ, models: ['before'] })))
  await vi.waitFor(() => expect(puts).toHaveLength(1))
  expect(puts[0].draft.organs.planner).toEqual({ models: ['before'], strategy: 'sequential', temperature: 0.2, max_tokens: null, reasoning_effort: null })
  puts[0].reply()
  const { data } = await first
  expect(data.config.organs.planner).toEqual(puts[0].draft.organs.planner)
  client.clear()
})


test('抽屉打开后页面已刷新，旧绑定或旧温度不能覆盖新值，其他器官的编辑不受影响', async () => {
  const before = base.organs.fixture
  for (const changed of [{ models: ['other'] }, { temperature: 0.5 }]) {
    const fresh = structuredClone(base)
    Object.assign(fresh.organs.fixture, changed)
    const { client, puts } = controlled(fresh)
    const edit = bindOrgan('fixture', organ => ({ ...organ, temperature: 0.3 }), before)
    await expect(queueModelsEdit(client, fresh, edit)).rejects.toBeInstanceOf(ModelsConflict)
    expect(puts).toHaveLength(0)
    client.clear()
  }
  const refreshed = structuredClone(base)
  refreshed.organs.planner = { ...before, models: [] }
  const { client, puts } = controlled(refreshed)
  const save = queueModelsEdit(client, refreshed, bindOrgan('fixture', o => ({ ...o, temperature: 0.3 }), before))
  await vi.waitFor(() => expect(puts).toHaveLength(1))
  expect(puts[0].draft.organs.planner.models).toEqual([])
  puts[0].reply()
  await save
  client.clear()
})


test('测试按声明的能力逐项进行，重试只包含失败检查', () => {
  const check = { sent: true, input: {}, reply: 'ok', capability: 'text' }
  expect(failedChecks({ checks: [check, { ...check, capability: 'tools', sent: false, error: '未发送' },
    { ...check, capability: 'vision', error: '失败' }] })).toEqual(['tools', 'vision'])
})

test('多条路线保持顺序，删除最后一条可用路线时明确影响', () => {
  const config = structuredClone(base)
  const view = { config, eligible_models: { fixture: ['before', 'second', 'third'] } }
  config.models[0].vision = true
  config.models.push({ ...model, name: 'second' }, { ...model, name: 'third' },
    { ...model, name: 'unused' }, { ...model, name: 'disabled', enabled: false })
  config.organs.fixture.models = ['before', 'third', 'missing', 'disabled', 'second']
  expect(affectedRoutes(view, ['before'])[0].after).toBe('third → second（失去视觉）')
  expect(affectedRoutes(view, ['unused'])).toEqual([])
  expect(removalMessage(view, ['before', 'third', 'second'])).toContain('无可用路线')
  expect(config.organs.fixture.models).toEqual(['before', 'third', 'missing', 'disabled', 'second'])
})

test('器官的零温度和不发送思考参数优先，继承时使用模型值', () => {
  const chat = { ...model, extra_params: { reasoning_effort: 'high' }, temperature: 0.7, max_tokens: 100 }
  expect(routeParameters(base.organs.fixture, chat)).toContain('温度 0.7（模型） · 回复上限 100（模型） · 思考 高（模型）')
  const explicit = { ...base.organs.fixture, temperature: 0, reasoning_effort: 'default' }
  expect(routeParameters(explicit, chat)).toContain('温度 0（器官） · 回复上限 100（模型） · 思考 不发送（器官指定）')
})
