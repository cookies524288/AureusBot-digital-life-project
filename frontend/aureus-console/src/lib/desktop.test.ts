import { expect, test, vi } from 'vitest'

import { connectDesktop } from './desktop'

test('desktop actions require both the launcher marker and the WebView bridge', () => {
  const webview = { postMessage: vi.fn(), addEventListener: vi.fn(), removeEventListener: vi.fn() }
  expect(connectDesktop({})).toBeUndefined()
  expect(connectDesktop({ __AUREUS_DESKTOP__: true })).toBeUndefined()
  expect(connectDesktop({ chrome: { webview } })).toBeUndefined()
  expect(webview.postMessage).not.toHaveBeenCalled()
})

test('the host reports actual window state, including an immediate reply to ready', () => {
  type Listener = (event: MessageEvent) => void
  const listeners = new Set<Listener>()
  const dispatch = (data: string) => listeners.forEach(listener => listener(new MessageEvent('message', { data })))
  const postMessage = vi.fn((command: string) => {
    if (command === 'ready') dispatch('maximized')
  })
  const webview = {
    postMessage,
    addEventListener(_type: string, listener: Listener) { listeners.add(listener) },
    removeEventListener(_type: string, listener: Listener) { listeners.delete(listener) },
  }
  const bridge = connectDesktop({ __AUREUS_DESKTOP__: true, chrome: { webview } })!
  const update = vi.fn()
  const stop = bridge.watchMaximized(update)
  bridge.send('toggle-maximize')
  expect(update.mock.calls).toEqual([[true]])
  dispatch('hide')
  dispatch('restored')
  stop()
  dispatch('maximized')
  expect(update.mock.calls).toEqual([[true], [false]])
  expect(postMessage.mock.calls).toEqual([['ready'], ['toggle-maximize']])
})
