import { QueryObserver } from '@tanstack/react-query'
import { afterEach, expect, test, vi } from 'vitest'

import { ApiError } from '../../lib/api'
import { createConsoleQueryClient } from '../../lib/query'
import { activityAccessError, activityKeys, createActivityRefresh } from './inbox-activity-refresh'

afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals() })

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
