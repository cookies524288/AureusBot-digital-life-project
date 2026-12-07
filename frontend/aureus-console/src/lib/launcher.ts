export const LAUNCHER_MARKER = /^aureus-launcher=([1-9]\d{0,4})\/([a-f0-9]{32})$/
const RECEIPT_POLL_MS = 2_000

export function launcherReceiptUrl(marker: string) {
  const match = LAUNCHER_MARKER.exec(marker)
  if (!match || Number(match[1]) > 65535) return null
  return `http://127.0.0.1:${match[1]}/${match[2]}`
}

export function claimLauncherReceipt() {
  const marker = location.hash.slice(1)
  if (launcherReceiptUrl(marker)) {
    window.name = marker
    history.replaceState(history.state, '', location.pathname + location.search)
  }
  return launcherReceiptUrl(window.name)
}

export function watchLauncherExit(url: string, onExit: () => void) {
  const controller = new AbortController()
  let timer: ReturnType<typeof setTimeout> | undefined
  async function poll() {
    try {
      const response = await fetch(url, { credentials: 'omit', cache: 'no-store', signal: controller.signal })
      if (response.ok && await response.text() === 'exited' && !controller.signal.aborted) {
        window.name = ''
        document.title = 'Aureus 已退出'
        onExit()
        window.close()
        return
      }
    } catch {
      if (controller.signal.aborted) return
    }
    if (!controller.signal.aborted) timer = setTimeout(poll, RECEIPT_POLL_MS)
  }
  void poll()
  return () => {
    controller.abort()
    clearTimeout(timer)
  }
}
