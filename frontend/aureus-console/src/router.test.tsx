import { parseConsoleSearch, stringifyConsoleSearch, validateLearningSearch } from './routes/learning/learning-search'
import { createMemoryHistory } from '@tanstack/react-router'
import { afterEach, expect, test, vi } from 'vitest'

import { resolveAuthNext, resolveRootBookmark } from './lib/bookmarks'
import { launcherReceiptUrl } from './lib/launcher'
import { createConsoleRouter } from './router'

afterEach(() => { vi.unstubAllGlobals() })

test('旧总览/时间线进入新路由；未迁书签保留完整旧哈希', () => {
  expect(resolveRootBookmark('#timeline')).toBe('/timeline')
  expect(resolveRootBookmark('#chat')).toBe('/chat')
  expect(resolveRootBookmark('#people')).toBe('/people')
  expect(resolveRootBookmark('#memory/profiles')).toBe('/memory/profiles')
  expect(resolveRootBookmark('#memory')).toBe('/memory')
  expect(resolveRootBookmark('#memory/text')).toBe('/memory/text')
  expect(resolveRootBookmark('#memory/graph')).toBe('/memory/graph')
  expect(resolveRootBookmark('#memory/transfer')).toBe('/memory/transfer')
  expect(resolveRootBookmark('#memory/flow')).toBe('/memory/flow')
  expect(resolveRootBookmark('#memory/operations')).toBe('/memory/text')
  expect(resolveRootBookmark('#inbox')).toBe('/inbox')
  expect(resolveRootBookmark('#config')).toBe('/config')
  expect(resolveRootBookmark('#persona')).toBe('/persona')
  expect(resolveRootBookmark('#keys')).toBe('/keys')
  expect(resolveRootBookmark('#prompts')).toBe('/prompts')
  expect(resolveRootBookmark('#overview')).toBe('/overview')
  expect(resolveRootBookmark('#monitor')).toBe('/monitor')
  expect(resolveRootBookmark('#monitor/logs')).toBe('/monitor/logs')
  expect(resolveRootBookmark('#images')).toBe('/memory/images')
  expect(resolveRootBookmark('#memory/images')).toBe('/memory/images')
  expect(resolveRootBookmark('#models')).toBe('/models')
  expect(resolveRootBookmark('#organs')).toBe('/organs')
  expect(resolveRootBookmark('#learning')).toBe('/learning')
  expect(resolveAuthNext('/plugins')).toBe('/plugins')
  expect(resolveRootBookmark('#unknown')).toBe('/overview')
  expect(resolveRootBookmark('#aureus-launcher=1234/' + 'a'.repeat(32))).toBe('/overview')
})

test('启动器回执只接受固定 127.0.0.1 地址，不能转成任意外站', () => {
  expect(launcherReceiptUrl('aureus-launcher=1234/' + 'b'.repeat(32))).toBe('http://127.0.0.1:1234/' + 'b'.repeat(32))
  expect(launcherReceiptUrl('aureus-launcher=65536/' + 'b'.repeat(32))).toBeNull()
  expect(launcherReceiptUrl('aureus-launcher=example.invalid/' + 'b'.repeat(32))).toBeNull()
})

test('401 在新页面挂载期间保留最新目的地，登录路由加载期间不覆盖它', () => {
  const next = resolveAuthNext('/timeline')
  expect(next).toBe('/timeline')
  expect(resolveAuthNext('/auth', next)).toBe('/timeline')
  expect(resolveAuthNext('/chat')).toBe('/chat')
  expect(resolveAuthNext('/auth', '/chat')).toBe('/chat')
  for (const destination of ['/people', '/memory', '/memory/profiles', '/memory/images', '/memory/text', '/memory/graph',
    '/monitor', '/monitor/logs', '/inbox', '/config', '/persona', '/keys', '/prompts', '/models', '/organs', '/learning', '/plugins']) {
    expect(resolveAuthNext(destination)).toBe(destination)
    expect(resolveAuthNext('/auth', destination)).toBe(destination)
  }
  expect(resolveAuthNext('/auth', '/memory')).toBe('/memory')
  expect(resolveAuthNext('/auth', 'https://example.invalid')).toBe('/overview')
})

test('两页与认证使用按需组件，壳配置路由错误边界和未知路由', () => {
  const router = createConsoleRouter(createMemoryHistory({ initialEntries: ['/overview'] }))
  for (const path of ['/overview', '/timeline', '/chat', '/people', '/memory', '/memory/profiles', '/memory/images',
    '/memory/text', '/memory/graph', '/auth/', '/monitor', '/monitor/logs', '/inbox', '/config', '/persona', '/keys', '/prompts', '/models', '/organs', '/learning', '/plugins']) {
    const route = Object.values(router.routesById).find(route => route.fullPath === path)
    expect(route?.options.component).toHaveProperty('preload')
  }
  expect(router.options.defaultErrorComponent).toBeTypeOf('function')
  expect(router.routeTree.options.notFoundComponent).toBeTypeOf('function')
  const monitorRoute = Object.values(router.routesById).find(route => route.fullPath === '/monitor')
  const monitorLogsRoute = Object.values(router.routesById).find(route => route.fullPath === '/monitor/logs')
  expect(monitorRoute?.parentRoute).toBe(monitorLogsRoute?.parentRoute)
  expect(monitorRoute?.parentRoute?.options.component).toHaveProperty('preload')
  expect(monitorRoute?.options.component).toHaveProperty('preload')
  expect(monitorLogsRoute?.options.component).toHaveProperty('preload')
  const matched = router.matchRoutes('/unrecognized')
  expect(matched.at(-1)?.globalNotFound).toBe(true)
})

test('插件深链接登录后返回同一命名空间，仅接受有效的本地路径', () => {
  for (const destination of ['/extensions/demo', '/extensions/demo/notes/today']) {
    expect(resolveAuthNext(destination)).toBe(destination)
    expect(resolveAuthNext('/auth', destination)).toBe(destination)
  }
  for (const destination of ['/extensions', '/extensions/demo/', '/extensions/demo/Notes', '//example.invalid']) {
    expect(resolveAuthNext('/auth', destination)).toBe('/overview')
  }
})

test('登录回跳保留同源学习页签和筛选', () => {
  const next = '/learning?tab=jargon&jargonSearch=%E5%AD%A6%E4%B9%A0'
  expect(resolveAuthNext('/learning', undefined, next.slice('/learning'.length))).toBe(next)
  expect(resolveAuthNext('/auth', next)).toBe(next)
  expect(resolveAuthNext('/auth', '//example.invalid/learning?tab=jargon')).toBe('/overview')
  expect(resolveAuthNext('/auth', '/learning/other?tab=jargon')).toBe('/overview')
  expect(resolveAuthNext('/auth', '/learning?tab=jargon#anchor')).toBe('/overview')
})

test('工作台 URL 对数字、JSON 和空值搜索均保留字面含义', () => {
  for (const value of ['true', 'null', '001', '"词语"', '[1,2]', '', '源与证据']) {
    const inbound = `?tab=jargon&jargonSearch=${encodeURIComponent(value)}`
    const search = parseConsoleSearch(inbound)
    expect(search.jargonSearch).toBe(value)
    const roundTrip = stringifyConsoleSearch({ ...search, tab: 'expression' })
    expect(parseConsoleSearch(roundTrip)).toEqual({ tab: 'expression', jargonSearch: value })
  }
})

test('旧学习书签不会添加默认页签，显式页签及筛选仍保留', () => {
  const defaults = stringifyConsoleSearch(validateLearningSearch(parseConsoleSearch('')))
  expect(resolveAuthNext('/learning', undefined, defaults)).toBe('/learning')
  expect(validateLearningSearch({ tab: 'unsupported', jargonSearch: 'null' })).toEqual({ jargonSearch: 'null' })
  expect(validateLearningSearch({ tab: 'expression' })).toEqual({ tab: 'expression' })
})
