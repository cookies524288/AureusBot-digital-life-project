export const legacyPages = [
  ['inbox', '平台'], ['chat', '私聊'], ['people', '人际'], ['memory', '长期记忆'], ['learning', '学习'],
  ['monitor', '观察'], ['persona', '人设'], ['models', '模型'], ['organs', '器官'], ['keys', '密钥'],
  ['prompts', 'Prompt 管理'], ['config', '设置'],
] as const

const legacyBookmarks = new Set<string>([...legacyPages.map(([id]) => id), 'monitor/logs', 'images'])

export function resolveRootBookmark(hash: string) {
  const page = hash.replace(/^#/, '')
  if (page === 'timeline') return '/timeline'
  if (legacyBookmarks.has(page)) return `/legacy#${page}`
  return '/overview'
}

export function resolveAuthNext(pathname: string, next?: unknown) {
  return pathname === '/timeline' || (pathname === '/auth' && next === '/timeline')
    ? '/timeline' as const : '/overview' as const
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
