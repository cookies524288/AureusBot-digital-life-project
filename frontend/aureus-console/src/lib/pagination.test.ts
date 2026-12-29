import { QueryObserver } from '@tanstack/react-query'
import { expect, test } from 'vitest'

import { ApiError } from './api'
import { pageIdentity, pagePlaceholder, pageView } from './pagination'
import { createConsoleQueryClient } from './query'

const filters = { page: 1, scope: 'a', search: '', status: 'known', size: 12 }
const key = (change: Partial<typeof filters> = {}) => ['list', { ...filters, ...change }] as const

function options(change: Partial<typeof filters> = {}) {
  const queryKey = key(change)
  return { queryKey, meta: { pageScope: pageIdentity(queryKey).scope } }
}

test.each([[403, false], [404, true]] as const)('Page 2 denial (%i) also retires page 1 in the same scope', async (status, clearOnNotFound) => {
  const client = createConsoleQueryClient()
  const first = options()
  const second = options({ page: 2 })
  const unrelated = options({ scope: 'b' })
  const queryFn = async () => [123]
  await client.fetchQuery({ ...first, queryFn })
  await client.fetchQuery({ ...unrelated, queryFn })
  await expect(client.fetchQuery({
    ...second, meta: { ...second.meta, clearOnNotFound },
    queryFn: async () => { throw new ApiError(status, '合成故障') },
  })).rejects.toMatchObject({ status })
  const observer = new QueryObserver(client, { ...first, queryFn })
  expect(observer.getCurrentResult().data).toBeUndefined()
  expect(client.getQueryData(unrelated.queryKey)).toEqual([123])
  expect((await observer.refetch()).data).toEqual([123])
  observer.destroy()
  client.clear()
})

test('A denial stops a late sibling read, while an ordinary 404 leaves a fresh sibling intact', async () => {
  const client = createConsoleQueryClient()
  const first = options()
  const second = options({ page: 2 })
  await client.fetchQuery({ ...first, queryFn: async () => [1] })
  const deny = (status: number) => client.fetchQuery({
    ...second, queryFn: async () => { throw new ApiError(status, '合成故障') },
  })
  await expect(deny(404)).rejects.toMatchObject({ status: 404 })
  expect(client.getQueryData(first.queryKey)).toEqual([1])
  let resolve!: (rows: number[]) => void
  const delayed = new Promise<number[]>(accept => { resolve = accept })
  const request = client.fetchQuery({ ...first, staleTime: 0, queryFn: () => delayed })
  const cancelled = expect(request).rejects.toThrow('CancelledError')
  await expect(deny(403)).rejects.toMatchObject({ status: 403 })
  resolve([2])
  await cancelled
  expect(client.getQueryData(first.queryKey)).toBeUndefined()
  client.clear()
})

test('An invalidated destination cannot expose active rows while refreshing, including after a failed read', async () => {
  const client = createConsoleQueryClient()
  const first = options()
  const second = options({ page: 2 })
  await client.fetchQuery({ ...first, queryFn: async () => [1] })
  await client.fetchQuery({ ...second, queryFn: async () => [2] })
  const observer = new QueryObserver(client, { ...first, queryFn: async () => [1] })
  const unsubscribe = observer.subscribe(() => {})
  await client.invalidateQueries({ queryKey: second.queryKey })
  const shown = pageIdentity(first.queryKey)
  const target = pageIdentity(second.queryKey)
  observer.setOptions({ ...second, queryFn: async () => { throw new ApiError(504, '合成故障') },
    placeholderData: pagePlaceholder(target, shown) })
  const pending = observer.getCurrentResult()
  expect(pending.isFetching).toBe(true)
  expect(pending.isPlaceholderData).toBe(false)
  const cache = client.getQueryCache()
  expect(pageView(pending, cache, target, shown)).toMatchObject({
    query: { isPlaceholderData: true, data: [1] }, page: 1,
  })
  expect(pageView(pending, cache, target, target).query).toBe(pending)
  const failed = await observer.refetch()
  expect(pageView(failed, cache, target, shown).query).toMatchObject({ isError: true, isPlaceholderData: true })
  observer.setOptions({ ...second, queryFn: async () => [3] })
  const refreshed = await observer.refetch()
  expect(pageView(refreshed, cache, target, shown)).toMatchObject({
    query: { isPlaceholderData: false, data: [3] }, page: 2,
  })
  unsubscribe()
  client.clear()
})

test('A held page keeps the authorized rows and never writes them into the new cache entry', () => {
  const client = createConsoleQueryClient()
  const rows = { items: [123], total: 40 }
  client.setQueryData(key(), rows)
  const observer = new QueryObserver<typeof rows>(client, { queryKey: key() })
  const shown = pageIdentity(key())
  const next = key({ page: 2 })
  observer.setOptions({ queryKey: next, placeholderData: pagePlaceholder(pageIdentity(next), shown) })
  expect(observer.getCurrentResult()).toMatchObject({ data: rows, isPlaceholderData: true })
  expect(client.getQueryData(next)).toBeUndefined()
  for (const filter of [{ scope: 'b' }, { search: 'other' }, { status: 'all' }, { size: 24 }]) {
    const queryKey = key({ page: 2, ...filter })
    observer.setOptions({ queryKey, placeholderData: pagePlaceholder(pageIdentity(queryKey), shown) })
    expect(observer.getCurrentResult().data).toBeUndefined()
  }
  observer.destroy()
  client.clear()
})

test('A numeric page or offset retains every preceding key dimension', () => {
  const page = (id: string, offset: number) => pageIdentity(['list', 'members', id, offset])
  expect(page('a', 0).scope).toBe(page('a', 20).scope)
  expect(page('a', 0).scope).not.toBe(page('b', 20).scope)
})

test('A stale observer cannot restore rows after invalidation, permission failure or a failed retry', async () => {
  const client = createConsoleQueryClient()
  const rows = { items: [123] }
  client.setQueryData(key(), rows)
  const previous = client.getQueryCache().find({ queryKey: key() })
  const target = pageIdentity(key({ page: 2 }))
  const placeholder = pagePlaceholder(target, pageIdentity(key()))
  expect(placeholder(rows, previous)).toBe(rows)
  expect(pagePlaceholder(target)(rows, previous)).toBeUndefined()
  await client.invalidateQueries({ queryKey: key() })
  expect(placeholder(rows, previous)).toBeUndefined()
  client.setQueryData(key(), rows)
  for (const status of [403, 504]) {
    const queryFn = async () => { throw new ApiError(status, '合成故障') }
    await expect(client.fetchQuery({ queryKey: key(), staleTime: 0, queryFn })).rejects.toMatchObject({ status })
    expect(placeholder(rows, previous)).toBeUndefined()
    expect(client.getQueryData(key())).toBeUndefined()
  }
  client.clear()
})
