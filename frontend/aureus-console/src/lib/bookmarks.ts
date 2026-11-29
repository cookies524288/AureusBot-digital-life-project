export const legacyPages = [
  ['inbox', '平台'], ['memory', '长期记忆'], ['learning', '学习'],
  ['monitor', '观察'], ['persona', '人设'], ['models', '模型'], ['organs', '器官'], ['keys', '密钥'],
  ['prompts', 'Prompt 管理'], ['config', '设置'],
] as const

const legacyBookmarks = new Set<string>([...legacyPages.map(([id]) => id), 'monitor/logs', 'images'])
export const consoleDestinations = ['/overview', '/timeline', '/chat', '/people', '/memory/profiles'] as const

export function resolveRootBookmark(hash: string) {
  const page = hash.replace(/^#/, '')
  const destination = consoleDestinations.find(path => path === `/${page}`)
  if (destination) return destination
  if (legacyBookmarks.has(page)) return `/legacy#${page}`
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
