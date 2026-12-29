import { apiFailure } from './api'
import { typedGetResponse, typedPost } from './typed-api'

const RESTART_WAIT_MS = 60_000
const RESTART_POLL_MS = 1_000
const RESTART_PROBE_MS = 3_000

export async function openTerminal() {
  await typedPost('/api/terminal/open', undefined)
}

export async function restartConsole() {
  const { instance } = await typedPost('/api/restart', undefined)
  if (!instance) throw new Error('服务未返回重启回执。')

  const deadline = performance.now() + RESTART_WAIT_MS
  while (performance.now() < deadline) {
    await new Promise(resolve => setTimeout(resolve, RESTART_POLL_MS))
    const probe = AbortSignal.timeout(RESTART_PROBE_MS)
    const response = await typedGetResponse('/api/status', {
      ignoreUnauthorized: true, signal: probe,
    }).catch((failure: unknown) => {
      if (!probe.aborted) throw failure
      return null
    })
    // 重启期间代理可能暂时连不上服务，收到新进程的回执后再刷新。
    if (!response || [0, 502, 503, 504].includes(response.status)) continue
    // 同旧控制台：过期会话刷新后由登录页接手。
    if (response.status === 401 || (response.ok && response.data?.restart_instance
      && response.data.restart_instance !== instance)) {
      location.reload()
      return
    }
    if (!response.ok) throw apiFailure(response)
  }
  throw new Error('暂未连上重启后的 Aureus，请稍后刷新页面。')
}
