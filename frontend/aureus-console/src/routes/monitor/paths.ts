export const MONITOR_STATUS_PATH = '/monitor'
export const MONITOR_LOGS_PATH = '/monitor/logs'

export function monitorDestination(pathname: string, hash = '') {
  if (pathname === MONITOR_STATUS_PATH || pathname === MONITOR_LOGS_PATH) return pathname
  if (pathname !== '/') return undefined
  if (hash === '#monitor') return MONITOR_STATUS_PATH
  if (hash === '#monitor/logs') return MONITOR_LOGS_PATH
  return undefined
}
