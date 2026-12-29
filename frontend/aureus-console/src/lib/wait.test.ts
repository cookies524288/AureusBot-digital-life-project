import { afterEach, expect, test, vi } from 'vitest'

import { beginActiveRequest, clearActiveRequests, getWaitMessage, runActiveRequest, subscribeWait } from './wait'

afterEach(() => {
  clearActiveRequests()
  vi.useRealTimers()
})

test('主动读取三秒和六十秒均不触发全局通知或轮询计时器', async () => {
  vi.useFakeTimers({ toFake: ['performance', 'setTimeout', 'clearTimeout'] })
  let resolve!: (value: string) => void
  const result = runActiveRequest(() => new Promise<string>(settle => { resolve = settle }))
  const listener = vi.fn()
  const unsubscribe = subscribeWait(listener)
  await vi.advanceTimersByTimeAsync(3_000)
  expect(getWaitMessage()).toBe('')
  await vi.advanceTimersByTimeAsync(57_000)
  expect(getWaitMessage()).toBe('')
  expect(listener).not.toHaveBeenCalled()
  expect(vi.getTimerCount()).toBe(0)
  unsubscribe()
  resolve('实际结果')
  await expect(result).resolves.toBe('实际结果')
  expect(getWaitMessage()).toBe('')
})

test('主动写入显示保存；离页或会话结束清状态', async () => {
  vi.useFakeTimers({ toFake: ['performance', 'setTimeout', 'clearTimeout'] })
  const finish = beginActiveRequest('save')
  await vi.advanceTimersByTimeAsync(4_000)
  expect(getWaitMessage()).toBe('正在保存（已 4 秒）')
  clearActiveRequests()
  finish()
  expect(getWaitMessage()).toBe('')
  expect(vi.getTimerCount()).toBe(0)
})

test('读取不占用保存提示，读取异常继续向调用方传递', async () => {
  vi.useFakeTimers({ toFake: ['performance', 'setTimeout', 'clearTimeout'] })
  const finishRead = beginActiveRequest()
  const finishSave = beginActiveRequest('save')
  await vi.advanceTimersByTimeAsync(3_000)
  expect(getWaitMessage()).toBe('正在保存（已 3 秒）')
  finishRead()
  await vi.advanceTimersByTimeAsync(57_000)
  expect(getWaitMessage()).toBe('正在保存（已 60 秒）')
  finishSave()
  expect(getWaitMessage()).toBe('')
  const failure = new Error('读取失败')
  await expect(runActiveRequest(() => Promise.reject(failure))).rejects.toBe(failure)
})
