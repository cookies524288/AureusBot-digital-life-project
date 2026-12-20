import { QueryClient } from '@tanstack/react-query'
import { afterEach, expect, test, vi } from 'vitest'
import { configFields, configKey, type ConfigData } from './config-data'
import { automaticKeys, editDraft, EDIT_DELAY, emptyDraft, globalDraft, qqDraft, runtimeEditor } from './runtime-draft'

const fake = vi.hoisted(() => ({ read: vi.fn(), write: vi.fn(), session: { mode: 'ready' } }))
vi.mock('../../lib/auth', () => ({ getAuth: () => fake.session }))
vi.mock('../../lib/typed-api', () => ({ typedGet: fake.read, typedPut: fake.write }))

const data: ConfigData = {
  exists: true, schema: { properties: { body: { properties: {
    sleep_enabled: { type: 'boolean', default: true, 'x-aureus-meta': { title: '睡眠', hint: '', tab: 'body' } },
    sample_retention_days: { type: 'integer', default: 30, minimum: 1, 'x-aureus-meta': { title: '保留期', hint: '', tab: 'body' } },
    chat_assets_enabled: { type: 'boolean', default: false, 'x-aureus-meta': { title: '允许采样', hint: '', tab: 'body' } },
  } } } },
  config: { body: { sleep_enabled: true, chat_assets_enabled: false, sample_retention_days: 30 } },
  biochemical_sources: {}, chat_meme_glossary_count: 0, readonly: [], password_sections: [], no_default: [],
  retention_warnings: { 'body.sample_retention_days': '永久删除' }, protected_resets: ['body.chat_assets_enabled'],
}
const fields = configFields(data)
const [sleep, retention, samples] = fields
samples.key = 'heartbeat.chat_assets_enabled'
const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
afterEach(() => { client.clear(); vi.useRealTimers(); vi.clearAllMocks() })

test('无效草稿和敏感确认不能随其他有效值提交', () => {
  const draft = editDraft(emptyDraft(), [[sleep, false], [retention, '0'], [samples, true]])
  expect(draft.errors[retention.key]).toBeTruthy()
  expect(automaticKeys(fields, draft, data)).toEqual([sleep.key])
  expect(automaticKeys(fields, editDraft(draft, [[retention, '15']]), data)).toEqual([sleep.key])
})

test('J06 快速输入只写末值，迟到回执不抹去新编辑或另一页草稿', async () => {
  vi.useFakeTimers()
  client.setQueryData(configKey, data)
  const other = editDraft(emptyDraft(), [[samples, true]])
  client.setQueryData(qqDraft, other)
  const editor = runtimeEditor(client, globalDraft, fields)
  let resolve!: (value: unknown) => void
  fake.write.mockReturnValueOnce(new Promise(done => { resolve = done }))
  fake.read.mockResolvedValue({ ...data, config: { body: { sample_retention_days: 43 } } })
  editor.schedule(editDraft(emptyDraft(), [[retention, '41']]), false)
  editor.schedule(editDraft(editor.read()!, [[retention, '43']]), false)
  expect(fake.write).not.toHaveBeenCalled()
  await vi.advanceTimersByTimeAsync(EDIT_DELAY)
  expect(fake.write).toHaveBeenCalledTimes(1)
  expect(fake.write.mock.calls[0][1]).toMatchObject({ changes: { body: { sample_retention_days: 43 } }, expected: { [retention.key]: 30 } })
  editor.schedule(editDraft(editor.read()!, [[retention, '55']]), false)
  resolve({ changed: [retention.key], restart_required: true })
  await vi.advanceTimersByTimeAsync(1)
  expect(editor.read()?.raw).toEqual({ [retention.key]: '55' })
  expect(editor.read()?.receipt).toBeUndefined()
  fake.write.mockResolvedValueOnce({ changed: [retention.key], restart_required: true })
  await vi.advanceTimersByTimeAsync(EDIT_DELAY)
  expect(fake.write.mock.calls[1][1]).toMatchObject({ expected: { [retention.key]: 43 } })
  expect(editor.read()?.undo?.previous).toEqual({ [retention.key]: 43 })
  expect(client.getQueryData(qqDraft)).toEqual(other)
})

test('有效开关立即提交，写入失败保留输入且不自动重试', async () => {
  vi.useFakeTimers()
  client.setQueryData(configKey, data)
  const editor = runtimeEditor(client, globalDraft, fields)
  fake.write.mockRejectedValueOnce(new Error('基线冲突'))
  editor.schedule(editDraft(emptyDraft(), [[sleep, false]]), true)
  expect(fake.write).toHaveBeenCalledTimes(1)
  await vi.advanceTimersByTimeAsync(EDIT_DELAY * 2)
  expect(editor.read()?.failed).toContain('基线冲突')
  expect(editor.read()?.raw[sleep.key]).toBe(false)
  expect(fake.write).toHaveBeenCalledTimes(1)
})

test('立即开关不会夹带仍在输入的有效数字', async () => {
  vi.useFakeTimers()
  client.setQueryData(configKey, data)
  const editor = runtimeEditor(client, globalDraft, fields)
  fake.write.mockResolvedValue({ changed: [sleep.key], restart_required: true })
  fake.read.mockResolvedValue(data)
  editor.schedule(editDraft(emptyDraft(), [[retention, '31']]), false)
  editor.schedule(editDraft(editor.read()!, [[sleep, false]]), true, [sleep.key])
  expect(fake.write.mock.calls[0][1].changes).toEqual({ body: { sleep_enabled: false } })
  await vi.advanceTimersByTimeAsync(EDIT_DELAY - 1)
  expect(fake.write).toHaveBeenCalledTimes(1)
  await vi.advanceTimersByTimeAsync(1)
  expect(fake.write.mock.calls[1][1].changes).toEqual({ body: { sample_retention_days: 31 } })
})

test('核对恢复和放弃时暂停当前页面延时写入，取消后只恢复当前有效草稿', async () => {
  vi.useFakeTimers()
  client.setQueryData(configKey, data)
  const editor = runtimeEditor(client, globalDraft, fields)
  const other = runtimeEditor(client, qqDraft, fields)
  fake.write.mockResolvedValue({ changed: [retention.key], restart_required: true })
  fake.read.mockResolvedValue(data)
  editor.schedule(editDraft(emptyDraft(), [[retention, '31']]), false)
  other.schedule(editDraft(emptyDraft(), [[retention, '38']]), false)
  runtimeEditor(client, globalDraft, fields).pause()
  await vi.advanceTimersByTimeAsync(EDIT_DELAY * 2)
  expect(fake.write).toHaveBeenCalledTimes(1)
  expect(fake.write.mock.calls[0][1].changes).toEqual({ body: { sample_retention_days: 38 } })
  editor.schedule(editor.read()!, false)
  await vi.advanceTimersByTimeAsync(EDIT_DELAY)
  expect(fake.write.mock.calls[1][1].changes).toEqual({ body: { sample_retention_days: 31 } })
})
