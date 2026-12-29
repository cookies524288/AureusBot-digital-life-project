import { afterEach, expect, test, vi } from 'vitest'

import { claimLauncherReceipt, watchLauncherExit } from './launcher'

afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals() })

test('片段归 window.name，退出回执独立于 API cookie，最终清标记与关闭页', async () => {
  vi.useFakeTimers()
  const marker = 'aureus-launcher=12345/' + 'c'.repeat(32)
  const browser = { name: '', close: vi.fn() }
  vi.stubGlobal('location', new URL(`http://127.0.0.1:7788/timeline#${marker}`))
  vi.stubGlobal('window', browser)
  const history = { state: { retained: true }, replaceState: vi.fn() }
  vi.stubGlobal('history', history)
  vi.stubGlobal('document', { title: 'Aureus' })
  expect(claimLauncherReceipt()).toBe('http://127.0.0.1:12345/' + 'c'.repeat(32))
  expect(browser.name).toBe(marker)
  expect(history.replaceState).toHaveBeenCalledWith(history.state, '', '/timeline')
  const fetch = vi.fn()
    .mockRejectedValueOnce(new TypeError('background disconnection'))
    .mockResolvedValueOnce(new Response('exited'))
  vi.stubGlobal('fetch', fetch)
  const exited = vi.fn()
  const stop = watchLauncherExit(claimLauncherReceipt()!, exited)
  await vi.advanceTimersByTimeAsync(2_000)
  expect(fetch.mock.calls[0][1]).toMatchObject({ credentials: 'omit', cache: 'no-store' })
  expect(exited).toHaveBeenCalledOnce()
  expect(browser.close).toHaveBeenCalledOnce()
  expect(browser.name).toBe('')
  expect(document.title).toBe('Aureus 已退出')
  stop()
  expect(vi.getTimerCount()).toBe(0)
})
