import { QueryObserver } from '@tanstack/react-query'
import { afterEach, expect, test, vi } from 'vitest'

import { ApiError } from './api'
import { createLiveQueryUpdates } from './live-query'
import { createConsoleQueryClient, overviewSnapshot } from './query'
import { getWaitMessage } from './wait'

afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals() })

test('30 秒内导航复用缓存、不自动重试或聚焦刷新', async () => {
  const client = createConsoleQueryClient()
  const queryFn = vi.fn().mockResolvedValue({ records: [1] })
  await client.fetchQuery({ queryKey: ['timeline'], queryFn })
  await client.fetchQuery({ queryKey: ['timeline'], queryFn })
  expect(queryFn).toHaveBeenCalledTimes(1)
  expect(client.getDefaultOptions().queries).toMatchObject({ staleTime: 30_000, retry: false, refetchOnWindowFocus: false })
  client.clear()
})

test('事件保留缓存、只标领域过期；250ms 后只后台刷新当前活动查询', async () => {
  vi.useFakeTimers({ toFake: ['performance', 'setTimeout', 'clearTimeout'] })
  vi.stubGlobal('document', Object.assign(new EventTarget(), { hidden: false }))
  const client = createConsoleQueryClient()
  const queryFn = vi.fn().mockResolvedValue({ records: ['fresh'] })
  client.setQueryData(['timeline', 'records'], { records: ['cached'] })
  client.setQueryData(['overview', 'snapshot'], { marker: 'unchanged' })
  const observer = new QueryObserver(client, { queryKey: ['timeline', 'records'], queryFn })
  const unsubscribe = observer.subscribe(() => {})
  const updates = createLiveQueryUpdates(client)
  updates.onEvent({ type: 'event', topic: 'timeline' })
  expect(client.getQueryData(['timeline', 'records'])).toEqual({ records: ['cached'] })
  expect(client.getQueryState(['timeline', 'records'])?.isInvalidated).toBe(true)
  expect(client.getQueryState(['overview', 'snapshot'])?.isInvalidated).toBe(true)
  await vi.advanceTimersByTimeAsync(249)
  expect(queryFn).not.toHaveBeenCalled()
  await vi.advanceTimersByTimeAsync(1)
  expect(queryFn).toHaveBeenCalledTimes(1)
  expect(client.getQueryData(['overview', 'snapshot'])).toEqual({ marker: 'unchanged' })
  expect(client.getQueryState(['overview', 'snapshot'])?.isInvalidated).toBe(true)
  expect(getWaitMessage()).toBe('')
  updates.stop()
  unsubscribe()
  client.clear()
})

test('总览 404 撤权后超时不再暴露缓存，普通 404 保留原策略', async () => {
  const client = createConsoleQueryClient()
  const queryKey = [...overviewSnapshot.queryKey]
  const other = ['optional']
  const previous = { records: ['cached'] }
  const fail = (status: number) => async () => { throw new ApiError(status, '合成故障') }
  client.setQueryData(queryKey, previous)
  client.setQueryData(other, previous)
  try {
    await expect(client.fetchQuery({ queryKey: other, staleTime: 0, queryFn: fail(404) }))
      .rejects.toMatchObject({ status: 404 })
    for (const status of [404, 504]) {
      await expect(client.fetchQuery({ ...overviewSnapshot, staleTime: 0, queryFn: fail(status) }))
        .rejects.toMatchObject({ status })
      expect(client.getQueryData(queryKey)).toBeUndefined()
      expect(client.getQueryState(queryKey)?.error).toMatchObject({ status })
      expect(client.getQueryData(other)).toBe(previous)
    }
  } finally {
    client.clear()
  }
})

test('资源 403 只清对应查询数据，并保留明确错误', async () => {
  const client = createConsoleQueryClient()
  client.setQueryData(['timeline'], { records: ['private'] })
  client.setQueryData(['overview'], { records: ['still authorized'] })
  await expect(client.fetchQuery({ queryKey: ['timeline'], staleTime: 0, queryFn: () => { throw new ApiError(403, '访问已撤回') } }))
    .rejects.toMatchObject({ status: 403 })
  expect(client.getQueryData(['timeline'])).toBeUndefined()
  expect(client.getQueryState(['timeline'])?.error?.message).toBe('访问已撤回')
  expect(client.getQueryData(['overview'])).toEqual({ records: ['still authorized'] })
  client.clear()
})

test.each(['resources', 'resync'].flatMap(topic => ['profiles', 'pictures', 'text'].map(resource => [topic, resource])))('%s 仅后台刷新活动 %s 页，未显示变体保持数据并标过期', async (topic, resource) => {
  vi.useFakeTimers({ toFake: ['performance', 'setTimeout', 'clearTimeout'] })
  vi.stubGlobal('document', Object.assign(new EventTarget(), { hidden: false }))
  const client = createConsoleQueryClient()
  const activeKey = ['memory', resource, { page: 0 }]
  const cachedKey = ['memory', resource, { page: 1 }]
  client.setQueryData(activeKey, { items: ['旧首页'] })
  client.setQueryData(cachedKey, { items: ['缓存次页'] })
  const queryFn = vi.fn().mockResolvedValue({ items: ['新首页'] })
  const observer = new QueryObserver(client, { queryKey: activeKey, queryFn })
  const unsubscribe = observer.subscribe(() => {})
  const updates = createLiveQueryUpdates(client)
  updates.onEvent({ type: 'event', topic })
  await vi.advanceTimersByTimeAsync(250)
  expect(queryFn).toHaveBeenCalledTimes(1)
  expect(client.getQueryData(activeKey)).toEqual({ items: ['新首页'] })
  expect(client.getQueryData(cachedKey)).toEqual({ items: ['缓存次页'] })
  expect(client.getQueryState(cachedKey)?.isInvalidated).toBe(true)
  expect(getWaitMessage()).toBe('')
  unsubscribe()
  updates.onEvent({ type: 'event', topic })
  await vi.advanceTimersByTimeAsync(1_000)
  expect(queryFn).toHaveBeenCalledTimes(1)
  updates.stop()
  client.clear()
})

test('持续事件不取消 500ms 读取；读取期间的变化完成后仍会同步', async () => {
  vi.useFakeTimers({ toFake: ['performance', 'setTimeout', 'clearTimeout'] })
  vi.stubGlobal('document', Object.assign(new EventTarget(), { hidden: false }))
  const client = createConsoleQueryClient()
  const aborted = vi.fn()
  let sourceRevision = 0
  const queryFn = vi.fn(({ signal }: { signal: AbortSignal }) => {
    const revision = sourceRevision
    signal.addEventListener('abort', aborted)
    return new Promise<{ revision: number }>(resolve => setTimeout(() => resolve({ revision }), 500))
  })
  client.setQueryData(['timeline', 'records'], { revision: -1 })
  const observer = new QueryObserver(client, { queryKey: ['timeline', 'records'], queryFn, staleTime: 0 })
  const unsubscribe = observer.subscribe(() => {})
  const updates = createLiveQueryUpdates(client)
  for (let index = 0; index < 30; index += 1) {
    await vi.advanceTimersByTimeAsync(100)
    sourceRevision += 1
    updates.onEvent({ type: 'event', topic: 'timeline' })
  }
  expect(aborted).not.toHaveBeenCalled()
  expect(client.getQueryData<{ revision: number }>(['timeline', 'records'])!.revision).toBeGreaterThan(-1)
  await vi.advanceTimersByTimeAsync(3_000)
  expect(client.getQueryData(['timeline', 'records'])).toEqual({ revision: 30 })
  expect(client.getQueryState(['timeline', 'records'])?.isInvalidated).toBe(false)
  expect(queryFn.mock.calls.length).toBeGreaterThan(1)
  expect(queryFn.mock.calls.length).toBeLessThanOrEqual(5)
  expect(aborted).not.toHaveBeenCalled()
  updates.stop()
  unsubscribe()
  client.clear()
})

test('在途读取撤权时清旧值；等候的实时事件不自动重试 403', async () => {
  vi.useFakeTimers({ toFake: ['performance', 'setTimeout', 'clearTimeout'] })
  vi.stubGlobal('document', Object.assign(new EventTarget(), { hidden: false }))
  const client = createConsoleQueryClient()
  const queryFn = vi.fn(() => new Promise<never>((_resolve, reject) => {
    setTimeout(() => reject(new ApiError(403, '访问已撤回')), 500)
  }))
  client.setQueryData(['timeline'], { private: 'fixture' })
  const observer = new QueryObserver(client, { queryKey: ['timeline'], queryFn, staleTime: 0 })
  const unsubscribe = observer.subscribe(() => {})
  const updates = createLiveQueryUpdates(client)
  await vi.advanceTimersByTimeAsync(100)
  updates.onEvent({ type: 'event', topic: 'timeline' })
  await vi.advanceTimersByTimeAsync(2_000)
  expect(queryFn).toHaveBeenCalledTimes(1)
  expect(client.getQueryData(['timeline'])).toBeUndefined()
  expect(client.getQueryState(['timeline'])?.error?.message).toBe('访问已撤回')
  updates.stop()
  unsubscribe()
  client.clear()
})

test('console 事件按 section 精准失效对应查询与 overview', async () => {
  vi.useFakeTimers({ toFake: ['performance', 'setTimeout', 'clearTimeout'] })
  vi.stubGlobal('document', Object.assign(new EventTarget(), { hidden: false }))
  const client = createConsoleQueryClient()
  client.setQueryData(['config', 'runtime'], { a: 1 })
  client.setQueryData(['models', 'config'], { b: 2 })
  client.setQueryData(['overview', 'snapshot'], { c: 3 })
  const updates = createLiveQueryUpdates(client)
  updates.onEvent({ type: 'event', topic: 'console', data: { section: 'config' } })
  expect(client.getQueryState(['config', 'runtime'])?.isInvalidated).toBe(true)
  expect(client.getQueryState(['overview', 'snapshot'])?.isInvalidated).toBe(true)
  expect(client.getQueryState(['models', 'config'])?.isInvalidated).toBe(true)
  client.setQueryData(['models', 'config'], { b: 3 })
  client.setQueryData(['config', 'runtime'], { a: 2 })
  updates.onEvent({ type: 'event', topic: 'console', data: { section: 'recall_tuning' } })
  expect(client.getQueryState(['config', 'runtime'])?.isInvalidated).toBe(true)
  expect(client.getQueryState(['models', 'config'])?.isInvalidated).toBe(false)
  updates.stop()
  client.clear()
})

test('资源事件失效相应学习查询，重连时失效整个学习工作台', () => {
  vi.useFakeTimers({ toFake: ['performance', 'setTimeout', 'clearTimeout'] })
  vi.stubGlobal('document', Object.assign(new EventTarget(), { hidden: false }))
  const client = createConsoleQueryClient()
  const profiles = ['memory', 'profiles']
  const inbox = ['inbox', 'catalog']
  const expression = ['learning', 'expression', 'list']
  const jargon = ['learning', 'jargon', 'chats']
  const emoji = ['learning', 'emoji', 'list']
  const overview = ['learning', 'overview', 'workbench-ids']
  for (const key of [profiles, inbox, expression, jargon, emoji, overview]) client.setQueryData(key, { items: [] })
  const updates = createLiveQueryUpdates(client)
  const stale = (key: string[]) => client.getQueryState(key)?.isInvalidated
  updates.onEvent({ type: 'event', topic: 'resources', data: { resource: 'expression' } })
  expect(stale(expression)).toBe(true)
  expect(stale(jargon)).toBe(false)
  expect(stale(profiles)).toBe(false)
  updates.onEvent({ type: 'event', topic: 'resources', data: { resource: 'language' } })
  expect(stale(jargon)).toBe(true)
  updates.onEvent({ type: 'event', topic: 'resources', data: { resource: 'emoji' } })
  expect(stale(emoji)).toBe(true)
  expect(stale(overview)).toBe(false)
  updates.onEvent({ type: 'event', topic: 'resources', data: { resource: 'images' } })
  expect(stale(profiles)).toBe(true)
  updates.onEvent({ type: 'event', topic: 'resync' })
  expect(stale(inbox)).toBe(true)
  expect(stale(overview)).toBe(true)
  updates.stop()
  client.clear()
})
