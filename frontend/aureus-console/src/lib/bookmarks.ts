import { GRAPH_MEMORY_PATH, MEMORY_FLOW_PATH, MEMORY_HOME_PATH, MEMORY_INSPECTION_PATH, MEMORY_OPERATIONS_PATH, MEMORY_TRANSFER_PATH, PICTURE_MEMORY_PATH, TEXT_MEMORY_PATH } from '../routes/memory/paths'

export const legacyPages: readonly (readonly [string, string])[] = []

const legacyBookmarks = new Set<string>(legacyPages.map(([id]) => id))
export const consoleDestinations = [
  '/overview', '/timeline', '/chat', '/people', MEMORY_HOME_PATH, '/memory/profiles', PICTURE_MEMORY_PATH, TEXT_MEMORY_PATH,
  GRAPH_MEMORY_PATH, MEMORY_TRANSFER_PATH, MEMORY_FLOW_PATH, MEMORY_OPERATIONS_PATH, MEMORY_INSPECTION_PATH,
  '/monitor', '/monitor/logs', '/inbox', '/config', '/persona', '/keys', '/prompts', '/models', '/organs', '/learning', '/plugins',
] as const

export function resolveRootBookmark(hash: string) {
  const page = hash.replace(/^#/, '')
  if (page === 'images') return PICTURE_MEMORY_PATH
  if (page === 'learning') return '/learning'
  if (legacyBookmarks.has(page)) return `/legacy#${page}`
  const destination = consoleDestinations.find(path => path === `/${page}`)
  if (destination) return destination
  return '/overview'
}

export function resolveAuthNext(pathname: string, next?: unknown) {
  return consoleDestinations.find(path => path === (pathname === '/auth' ? next : pathname)) ?? '/overview'
}

export function prepareEntryLocation() {
  if (location.pathname !== '/') return true
  const target = resolveRootBookmark(location.hash)
  if (target.startsWith('/legacy')) {
    location.replace(target)
    return false
  }
  history.replaceState(history.state, '', target + location.search)
  return true
}
