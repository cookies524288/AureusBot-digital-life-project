import { QueryObserver } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'

import { createLiveQueryUpdates } from './live-query'
import { coverageKeys, createConsoleQueryClient, learningResourceKeys, memoCapacityKey, queryKeys } from './query'

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('document', Object.assign(new EventTarget(), { hidden: false }))
})
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals() })

function watch(key: readonly unknown[], initial: string) {
  const client = createConsoleQueryClient()
  let server = initial
  const read = vi.fn(async () => server)
  client.setQueryData(key, initial)
  const observer = new QueryObserver(client, { queryKey: key, queryFn: read })
  const unsubscribe = observer.subscribe(() => {})
  return { client, read, observer, write: (value: string) => { server = value },
    stop: () => { unsubscribe(); client.clear() } }
}

test('重连刷新活动控制台数据，保留禁用的草稿并让非活动缓存下次补读', async () => {
  const state = watch(['models', 'config'], '旧模型')
  const updates = createLiveQueryUpdates(state.client)
  const draft = { values: { timeout: 21 } }
  const readDraft = vi.fn(async () => draft)
  state.client.setQueryData(['config', 'draft'], draft)
  const draftObserver = new QueryObserver(state.client, {
    queryKey: ['config', 'draft'], queryFn: readDraft, enabled: false,
  })
  const unsubscribe = draftObserver.subscribe(() => {})
  const readInactive = vi.fn(async () => '新插件')
  state.client.setQueryData(['plugins', 'list'], '旧插件')
  state.write('新模型')
  updates.onEvent({ type: 'event', topic: 'resync' })
  await vi.advanceTimersByTimeAsync(250)
  expect(state.read).toHaveBeenCalledOnce()
  expect(state.observer.getCurrentResult().data).toBe('新模型')
  expect(state.client.getQueryData(['config', 'draft'])).toEqual(draft)
  expect(readDraft).not.toHaveBeenCalled()
  expect(state.client.getQueryState(['plugins', 'list'])?.isInvalidated).toBe(true)
  await state.client.fetchQuery({ queryKey: ['plugins', 'list'], queryFn: readInactive })
  expect(readInactive).toHaveBeenCalledOnce()
  expect(state.client.getQueryData(['plugins', 'list'])).toBe('新插件')
  unsubscribe(); updates.stop(); state.stop()
})

test.each([
  ['people', ['memory', 'profiles', { page: 0 }]],
  ['keys', ['models', 'config']],
  ['organs', ['prompts', 'catalog']],
  ['models', ['prompts', 'catalog']],
  ['theme-packs', ['theme-packs']],
  ['config', queryKeys.qzoneStatus],
  ['memos', memoCapacityKey],
] as const)('%s 事件补读真实依赖数据并合并重复通知', async (section, key) => {
  const state = watch(key, '旧内容')
  const updates = createLiveQueryUpdates(state.client)
  state.write('更新后的内容')
  updates.onEvent({ type: 'event', topic: 'console', data: { section } })
  updates.onEvent({ type: 'event', topic: 'console', data: { section } })
  await vi.advanceTimersByTimeAsync(250)
  expect(state.read).toHaveBeenCalledOnce()
  expect(state.client.getQueryData(key)).toBe('更新后的内容')
  updates.stop(); state.stop()
})

test('收件箱更新会刷新总览的全局未读数', async () => {
  const key = ['overview', 'snapshot']
  const state = watch(key, '未读 1 条')
  const updates = createLiveQueryUpdates(state.client)
  state.write('未读 2 条')
  updates.onEvent({ type: 'event', topic: 'inbox' })
  await vi.advanceTimersByTimeAsync(250)
  expect(state.client.getQueryData(key)).toBe('未读 2 条')
  updates.stop(); state.stop()
})

test.each([queryKeys.sessionSettings, learningResourceKeys.expression, learningResourceKeys.jargon].map(key => ({ key })))(
  'session settings updates refresh $key, ordinary inbox messages do not', async ({ key }) => {
    const state = watch(key, 'initial')
    const updates = createLiveQueryUpdates(state.client)
    state.client.setQueryData(learningResourceKeys.emoji, 'unchanged')
    updates.onEvent({ type: 'event', topic: 'inbox' })
    await vi.advanceTimersByTimeAsync(250)
    expect(state.read).not.toHaveBeenCalled()
    state.write('updated')
    for (let index = 0; index < 2; index++) {
      updates.onEvent({ type: 'event', topic: 'inbox', data: { session_settings: true } })
    }
    await vi.advanceTimersByTimeAsync(250)
    expect(state.read).toHaveBeenCalledOnce()
    expect(state.client.getQueryData(key)).toBe('updated')
    expect(state.client.getQueryState(learningResourceKeys.emoji)?.isInvalidated).toBe(false)
    updates.onEvent({ type: 'event', topic: 'resync' })
    await vi.advanceTimersByTimeAsync(250)
    expect(state.read).toHaveBeenCalledTimes(2)
    updates.stop(); state.stop()
  },
)

test('连续视野通知合并为一次快照读取', async () => {
  const key = ['monitor', 'pseudo-cli']
  const state = watch(key, '大厅')
  const updates = createLiveQueryUpdates(state.client)
  state.write('测试群第二页')
  updates.onEvent({ type: 'event', topic: 'viewport' })
  updates.onEvent({ type: 'event', topic: 'viewport' })
  await vi.advanceTimersByTimeAsync(250)
  expect(state.read).toHaveBeenCalledOnce()
  expect(state.client.getQueryData(key)).toBe('测试群第二页')
  updates.stop(); state.stop()
})

test.each(['viewport', 'inbox', 'round', 'timeline'] as const)('%s 通知会刷新最近一次入模上下文', async topic => {
  const key = ['monitor', 'pseudo-cli']
  const state = watch(key, '旧上下文')
  const updates = createLiveQueryUpdates(state.client)
  state.write('新大厅或会话上下文')
  updates.onEvent({ type: 'event', topic })
  await vi.advanceTimersByTimeAsync(250)
  expect(state.read).toHaveBeenCalledOnce()
  expect(state.client.getQueryData(key)).toBe('新大厅或会话上下文')
  updates.stop(); state.stop()
})

test.each([queryKeys.qqStatus, queryKeys.qzoneStatus, ['theme-packs']].map(key => ({ key })))(
  '重同步刷新 $key，可见时才读取积压事件', async ({ key }) => {
    const state = watch(key, '旧内容')
    const updates = createLiveQueryUpdates(state.client)
    Object.assign(document, { hidden: true })
    state.write('新内容')
    updates.onEvent({ type: 'event', topic: 'resync' })
    await vi.advanceTimersByTimeAsync(30_000)
    expect(state.read).not.toHaveBeenCalled()
    Object.assign(document, { hidden: false })
    document.dispatchEvent(new Event('visibilitychange'))
    await vi.advanceTimersByTimeAsync(250)
    expect(state.client.getQueryData(key)).toBe('新内容')
    if (key[0] !== 'theme-packs') {
      state.write('回执已更新')
      updates.onEvent({ type: 'event', topic: 'timeline', data: { event_type: 'qzone_action' } })
      await vi.advanceTimersByTimeAsync(250)
      expect(state.client.getQueryData(key)).toBe('回执已更新')
    }
    updates.stop(); state.stop()
  },
)

test.each([
  { key: [...coverageKeys.organs, 'text_embedding', 4], section: 'models' },
  { key: [...coverageKeys.organs, 'image_embedding', 1], section: 'organs' },
  { key: coverageKeys.emoji, section: 'models' },
  { key: coverageKeys.emoji, section: 'organs' },
])('discard a late snapshot for $key after $section changes', async ({ key, section }) => {
  const client = createConsoleQueryClient()
  const updates = createLiveQueryUpdates(client)
  let finish!: (value: string) => void
  const old = new Promise<string>(resolve => { finish = resolve })
  const read = vi.fn().mockReturnValueOnce(old).mockResolvedValue('new')
  const observer = new QueryObserver(client, { queryKey: key, queryFn: read })
  const snapshots: unknown[] = []
  const unsubscribe = observer.subscribe(result => snapshots.push(result.data))
  const list = [...learningResourceKeys.emoji, 'list']
  client.setQueryData(list, 'catalog')
  expect(read).toHaveBeenCalledOnce()
  for (let i = 0; i < 2; i++) updates.onEvent({ type: 'event', topic: 'console', data: { section } })
  await vi.advanceTimersByTimeAsync(250)
  expect(client.getQueryData(key)).toBe('new')
  finish('old')
  await vi.advanceTimersByTimeAsync(1000)
  expect(snapshots).not.toContain('old')
  expect(client.getQueryState(list)?.isInvalidated).toBe(false)
  expect(read).toHaveBeenCalledTimes(2)
  unsubscribe(); updates.stop(); client.clear()
})

test('model changes do not open a disabled sticker report or a closed organ drawer', async () => {
  const client = createConsoleQueryClient()
  const updates = createLiveQueryUpdates(client)
  const read = vi.fn(async () => 'disabled')
  const observer = new QueryObserver(client, { queryKey: coverageKeys.emoji, queryFn: read, enabled: false })
  const unsubscribe = observer.subscribe(() => {})
  const closed = [...coverageKeys.organs, 'image_embedding', 1]
  client.setQueryData(closed, 'old')
  updates.onEvent({ type: 'event', topic: 'console', data: { section: 'models' } })
  await vi.advanceTimersByTimeAsync(500)
  expect(read).not.toHaveBeenCalled()
  expect(client.getQueryState(closed)?.isInvalidated).toBe(true)
  unsubscribe(); updates.stop(); client.clear()
})
