import { QueryObserver } from '@tanstack/react-query'
import { afterEach, expect, test, vi } from 'vitest'

import { ApiError } from '../../lib/api'
import { createConsoleQueryClient } from '../../lib/query'
import { watchReadFailures } from '../live-round-data'
import { activityAccessError, activityKeys, createActivityRefresh } from './inbox-activity-refresh'

afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals() })

test('活动与实时读取独立累计失败，另一个会话和成功的同级请求不干扰', async () => {
  const client = createConsoleQueryClient()
  const [activity, round] = activityKeys('synthetic-thread')
  const report = vi.fn()
  const stop = watchReadFailures(client, round, report)
  const failure = new ApiError(500, '合成读取失败')
  const fail = (queryKey = round) => client.fetchQuery({ queryKey, staleTime: 0, queryFn: async () => { throw failure } })
  try {
    await expect(fail()).rejects.toBe(failure)
    await expect(fail(activityKeys('other')[1])).rejects.toBe(failure)
    await client.fetchQuery({ queryKey: activity, queryFn: async () => '成功' })
    await expect(fail()).rejects.toBe(failure)
    await expect(fail()).rejects.toBe(failure)
    expect(report.mock.calls).toEqual([[failure, 1], [failure, 2], [failure, 3]])
    await client.fetchQuery({ queryKey: round, queryFn: async () => '恢复' })
    expect(report).toHaveBeenLastCalledWith(null, 0)
    await expect(fail()).rejects.toBe(failure)
    expect(report).toHaveBeenLastCalledWith(failure, 1)
    stop()
    await expect(fail()).rejects.toBe(failure)
    expect(report).toHaveBeenCalledTimes(5)
  } finally {
    stop()
    client.clear()
  }
})

test('持续事件不会打断慢活动读取；在途变化于完成后补刷，离页丢弃待刷工作', async () => {
  vi.useFakeTimers()
  vi.stubGlobal('document', new EventTarget())
  vi.stubGlobal('window', new EventTarget())
  vi.stubGlobal('navigator', { onLine: true })
  const client = createConsoleQueryClient()
  const identity = 'synthetic-thread'
  const [queryKey, roundKey] = activityKeys(identity)
  const calls = [vi.fn(), vi.fn()]
  const finishes = [vi.fn(), vi.fn()]
  const cancels = vi.fn()
  const unsubscribes = [queryKey, roundKey].map((key, index) => {
    client.setQueryData(key, 0)
    return new QueryObserver(client, { queryKey: key, staleTime: Infinity,
      queryFn: async ({ signal }) => {
        calls[index]()
        signal.addEventListener('abort', cancels)
        await new Promise(resolve => setTimeout(resolve, 500))
        finishes[index]()
        return calls[index].mock.calls.length
      },
    }).subscribe(() => undefined)
  })
  const updates = createActivityRefresh(client, identity)
  try {
    for (let eventIndex = 0; eventIndex < 8; eventIndex += 1) {
      updates.refresh()
      await vi.advanceTimersByTimeAsync(200)
    }
    expect(cancels).not.toHaveBeenCalled()
    for (const finish of finishes) expect(finish).toHaveBeenCalledTimes(2)
    for (const call of calls) expect(call).toHaveBeenCalledTimes(3)
    await vi.advanceTimersByTimeAsync(1_500)
    for (const finish of finishes) expect(finish).toHaveBeenCalledTimes(4)
    for (const call of calls) expect(call).toHaveBeenCalledTimes(4)

    updates.refresh()
    await vi.advanceTimersByTimeAsync(200)
    updates.refresh()
    updates.stop()
    await vi.advanceTimersByTimeAsync(1_000)
    for (const call of calls) expect(call).toHaveBeenCalledTimes(5)
    for (const finish of finishes) expect(finish).toHaveBeenCalledTimes(5)
    expect(cancels).not.toHaveBeenCalled()
  } finally {
    updates.stop()
    unsubscribes.forEach(unsubscribe => unsubscribe())
    client.clear()
  }
})
test('活动详情、活动轮次、输入态分别识别撤权，不被其他读取的500遮蔽', () => {
  const failed = new ApiError(500, '合成读取失败')
  const denied = new ApiError(403, '合成撤权')
  expect(activityAccessError(denied, failed, failed)).toBe(denied)
  expect(activityAccessError(failed, denied, failed)).toBe(denied)
  expect(activityAccessError(failed, failed, denied)).toBe(denied)
  expect(activityAccessError(failed, null, failed)).toBeUndefined()
})

