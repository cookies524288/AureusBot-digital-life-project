type WindowCommand = 'open-root' | 'minimize' | 'toggle-maximize' | 'hide' | 'theme-light' | 'theme-dark'

export interface DesktopBridge {
  send(command: WindowCommand): void
  watchMaximized(update: (maximized: boolean) => void): () => void
}

interface WebView {
  postMessage(command: WindowCommand | 'ready'): void
  addEventListener(type: 'message', listener: (event: MessageEvent) => void): void
  removeEventListener(type: 'message', listener: (event: MessageEvent) => void): void
}

interface DesktopHost {
  __AUREUS_DESKTOP__?: boolean
  chrome?: { webview?: WebView }
}

// The launcher marks the top document before the shared bundle runs (D435).
export function connectDesktop(host: DesktopHost): DesktopBridge | undefined {
  const view = host.chrome?.webview
  if (host.__AUREUS_DESKTOP__ !== true || !view) return
  return {
    send(command) { view.postMessage(command) },
    watchMaximized(update) {
      function onWindowState({ data }: MessageEvent) {
        if (data === 'maximized' || data === 'restored') update(data === 'maximized')
      }
      view.addEventListener('message', onWindowState)
      view.postMessage('ready')
      return () => view.removeEventListener('message', onWindowState)
    },
  }
}

export const desktopBridge = connectDesktop(globalThis as DesktopHost)
