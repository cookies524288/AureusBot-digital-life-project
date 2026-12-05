import { afterEach, expect, test, vi } from 'vitest'

import { beginActiveRequest, beginInitialRead, clearActiveRequests, getWaitMessage, hasInitialReads, runActiveRequest, subscribeInitialReads } from './wait'

afterEach(() => {
  clearActiveRequests()
  vi.useRealTimers()
})

test('主动读取三秒显示等待，更新秒数，六十秒不取消，完成后立即隐藏', async () => {
  vi.useFakeTimers({ toFake: ['performance', 'setTimeout', 'clearTimeout'] })
  let resolve!: (value: string) => void
  const result = runActiveRequest(() => new Promise<string>(settle => { resolve = settle }))
  await vi.advanceTimersByTimeAsync(2_999)
  expect(getWaitMessage()).toBe('')
  await vi.advanceTimersByTimeAsync(1)
  expect(getWaitMessage()).toBe('后端忙，仍在加载（已 3 秒）')
  await vi.advanceTimersByTimeAsync(57_000)
  expect(getWaitMessage()).toContain('后端长时间没有响应（已 60 秒）')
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

test('首屏就绪只等待首读，离页清理后立即释放', () => {
  const changes: boolean[] = []
  const unsubscribe = subscribeInitialReads(() => changes.push(hasInitialReads()))
  const finishSave = beginActiveRequest('save')
  const finishRead = beginInitialRead()
  expect(getWaitMessage()).toBe('')
  expect(hasInitialReads()).toBe(true)
  finishSave()
  clearActiveRequests()
  finishRead()
  expect(changes).toEqual([true, false])
  unsubscribe()
})
