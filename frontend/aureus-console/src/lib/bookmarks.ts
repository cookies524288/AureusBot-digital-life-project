import { GRAPH_MEMORY_PATH, MEMORY_FLOW_PATH, MEMORY_HOME_PATH, MEMORY_INSPECTION_PATH, MEMORY_OPERATIONS_PATH, MEMORY_TRANSFER_PATH, PICTURE_MEMORY_PATH, PROFILE_MAINTENANCE_PATH, TEXT_MEMORY_PATH } from '../routes/memory/paths'
import { MONITOR_LOGS_PATH, MONITOR_STATUS_PATH } from '../routes/monitor/paths'

export const consoleDestinations = [
  '/overview', '/timeline', '/chat', '/people', MEMORY_HOME_PATH, PROFILE_MAINTENANCE_PATH, PICTURE_MEMORY_PATH, TEXT_MEMORY_PATH,
  GRAPH_MEMORY_PATH, MEMORY_TRANSFER_PATH, MEMORY_FLOW_PATH, MEMORY_OPERATIONS_PATH, MEMORY_INSPECTION_PATH,
  MONITOR_STATUS_PATH, MONITOR_LOGS_PATH, '/inbox', '/config', '/persona', '/keys', '/prompts', '/models', '/organs', '/learning', '/plugins',
] as const

type ExtensionDestination = `/extensions/${string}`
type LearningDestination = `/learning?${string}`
export type ConsoleDestination = typeof consoleDestinations[number] | ExtensionDestination | LearningDestination

export function isExtensionDestination(value: unknown): value is ExtensionDestination {
  return typeof value === 'string'
    && /^\/extensions\/[a-z0-9][a-z0-9-]{0,63}(?:\/[a-z0-9][a-z0-9-]{0,63})*$/.test(value)
}

export function isLearningDestination(value: unknown): value is LearningDestination {
  return typeof value === 'string' && /^\/learning\?[^#\u0000-\u0020\u007f]+$/.test(value)
}

export function parseConsoleDestination(value: unknown): ConsoleDestination | undefined {
  if (isLearningDestination(value)) return value
  return isExtensionDestination(value) ? value : consoleDestinations.find(path => path === value)
}

export function resolveRootBookmark(hash: string) {
  const page = hash.replace(/^#/, '')
  if (`/${page}` === MEMORY_OPERATIONS_PATH || `/${page}` === MEMORY_INSPECTION_PATH) return TEXT_MEMORY_PATH
  if (page === 'images') return PICTURE_MEMORY_PATH
  if (page === 'learning') return '/learning'
  const destination = consoleDestinations.find(path => path === `/${page}`)
  if (destination) return destination
  return '/overview'
}

export function resolveAuthNext(pathname: string, next?: unknown, search = '') {
  const target = pathname === '/auth' ? next : pathname === '/learning' ? pathname + search : pathname
  return parseConsoleDestination(target) ?? '/overview'
}

export function prepareEntryLocation() {
  if (location.pathname !== '/') return true
  const target = resolveRootBookmark(location.hash)
  history.replaceState(history.state, '', target + location.search)
  return true
}
