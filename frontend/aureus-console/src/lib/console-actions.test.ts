import { afterEach, expect, test, vi } from 'vitest'

import { setUnauthorizedHandler } from './api'
import { restartConsole } from './console-actions'

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  setUnauthorizedHandler(() => {})
})

test('重启确认后会话过期，刷新并由登录页接手', async () => {
  vi.useFakeTimers()
  const reload = vi.fn()
  const unauthorized = vi.fn()
  vi.stubGlobal('location', { reload })
  setUnauthorizedHandler(unauthorized)
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json({ instance: 'old-instance' }))
    .mockResolvedValueOnce(Response.json({ detail: '会话已过期' }, { status: 401 }))
  vi.stubGlobal('fetch', fetch)

  const result = restartConsole()
  await vi.runAllTimersAsync()
  await result

  expect(fetch.mock.calls.map(([path, options]) => [path, options.method]))
    .toEqual([['/api/restart', 'POST'], ['/api/status', 'GET']])
  expect(reload).toHaveBeenCalledOnce()
  expect(unauthorized).not.toHaveBeenCalled()
})

test('重启请求被拒绝，保留服务给出的错误', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ detail: '同源检查失败' }, { status: 403 })))
  await expect(restartConsole()).rejects.toThrow('同源检查失败')
})
