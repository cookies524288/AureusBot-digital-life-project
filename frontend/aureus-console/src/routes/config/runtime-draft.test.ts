import { QueryClient } from '@tanstack/react-query'
import { ApiError } from '../../lib/api'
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

const memo = { ...retention, key: 'heartbeat.memos_max_items', section: 'heartbeat',
  field: 'memos_max_items', original: 3, effect: 'live' as const }
const memoData = { ...data, config: { ...data.config, heartbeat: { memos_max_items: 3 } },
  retention_warnings: { [memo.key]: '会永久删除清单中的备忘录' } }

test('保存值低于生效值时仍核对备忘录，失败的清单不能自动重试', async () => {
  vi.useFakeTimers()
  const settings = { ...memoData, pending_runtime: { [memo.key]: 6 } }
  client.setQueryData(configKey, settings)
  const editor = runtimeEditor(client, globalDraft, [memo])
  editor.schedule(editDraft(emptyDraft(), [[memo, '4']]), false)
  await vi.advanceTimersByTimeAsync(EDIT_DELAY)
  expect(fake.write).not.toHaveBeenCalled()
  const detail = { code: 'memo_capacity_review_required', message: '请重新预览备忘录' }
  fake.write.mockRejectedValueOnce(new ApiError(409, detail.message, null, { detail }))
  await editor.save([memo.key], undefined, true, { snapshot: 'old-review', saved_limit: 3 })
  expect(fake.write.mock.calls[0][1]).toMatchObject({
    changes: { heartbeat: { memos_max_items: 4 } }, expected: { [memo.key]: 3 },
    confirm_retention: true, memo_capacity_snapshot: 'old-review',
  })
  expect(editor.read()?.failed).toContain('请重新预览备忘录')
  expect(editor.read()?.raw[memo.key]).toBe('4')
  await vi.advanceTimersByTimeAsync(EDIT_DELAY * 2)
  expect(fake.write).toHaveBeenCalledTimes(1)
})

test('备忘录设置已生效，仍提示其他设置等待重启，清理条数单列', async () => {
  client.setQueryData(configKey, memoData)
  const editor = runtimeEditor(client, globalDraft, [memo, sleep])
  editor.write(editDraft(emptyDraft(), [[memo, '2'], [sleep, false]]))
  fake.write.mockResolvedValueOnce({ changed: [memo.key, sleep.key], restart_required: true, memos_removed: 1 })
  fake.read.mockRejectedValueOnce(new Error('重新读取失败'))
  await editor.save([memo.key, sleep.key], undefined, true, { snapshot: 'confirmed', saved_limit: 5 })
  expect(fake.write.mock.calls[0][1].expected).toEqual({ [memo.key]: 5, [sleep.key]: true })
  expect(editor.read()?.undo?.previous).toEqual({ [memo.key]: 5, [sleep.key]: true })
  expect(client.getQueryData<ConfigData>(configKey)?.pending_runtime).toEqual({ [sleep.key]: true })
  expect(editor.read()?.receipt).toContain('已删除 1 条备忘录')
  expect(editor.read()?.receipt).toContain('重启后生效')
  expect(editor.read()?.failed).toContain('已保存')
})

test('混合保存后即使重读失败也只保留真实的待重启差异', async () => {
  const live = { ...sleep, effect: 'live' as const }
  client.setQueryData(configKey, { ...data, pending_runtime: { 'time.timezone': null } })
  const editor = runtimeEditor(client, globalDraft, [live, retention])
  editor.write(editDraft(emptyDraft(), [[live, false], [retention, '31']]))
  fake.write.mockResolvedValueOnce({ changed: [live.key, retention.key], restart_required: true })
  fake.read.mockRejectedValueOnce(new Error('重新读取失败'))
  await editor.save([live.key, retention.key])
  expect(client.getQueryData<ConfigData>(configKey)?.pending_runtime).toEqual({
    'time.timezone': null, [retention.key]: 30,
  })
  expect(editor.read()?.receipt).toContain('仍有差异的设置重启后生效')
})

test('文件提交后清理失败时只提示清理未完成，不自动重新保存或清理', async () => {
  vi.useFakeTimers()
  client.setQueryData(configKey, memoData)
  const editor = runtimeEditor(client, globalDraft, [memo])
  editor.write(editDraft(emptyDraft(), [[memo, '2']]))
  const detail = { code: 'memo_cleanup_incomplete', message: '已保存为 2 条，当前生效 2 条。请重新预览后清理。' }
  fake.write.mockRejectedValueOnce(new ApiError(500, detail.message, null, { detail }))
  await editor.save([memo.key], undefined, true, { snapshot: 'reviewed', saved_limit: 3 })
  expect(editor.read()?.failed).toBe(detail.message)
  expect(editor.read()?.raw).toEqual({})
  expect(client.getQueryState(configKey)?.isInvalidated).toBe(true)
  await vi.advanceTimersByTimeAsync(EDIT_DELAY * 2)
  expect(fake.write).toHaveBeenCalledTimes(1)
})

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
