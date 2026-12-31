import { parseConsoleSearch, stringifyConsoleSearch, validateLearningSearch } from './routes/learning/learning-search'
import { createMemoryHistory, RouterContextProvider } from '@tanstack/react-router'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, test, vi } from 'vitest'

import { resolveAuthNext, resolveRootBookmark } from './lib/bookmarks'
import { launcherReceiptUrl } from './lib/launcher'
import { createConsoleRouter } from './router'
import { PageFrame } from './ui/PageFrame'
import * as startup from './ui/motion/startup'

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks() })

test('路由失败只在缺少外壳时接管首屏，嵌套错误保留外壳的唯一主区', () => {
  const router = createConsoleRouter(createMemoryHistory({ initialEntries: ['/timeline'] }))
  const ErrorView = router.options.defaultErrorComponent!
  const handoff = vi.spyOn(startup, 'useStartupPage')
  const failure = <ErrorView error={new Error('合成加载失败')} reset={() => {}} />
  const render = (embedded: boolean) => renderToStaticMarkup(<RouterContextProvider router={router}>
    {embedded ? <PageFrame>{failure}</PageFrame> : failure}
  </RouterContextProvider>)
  expect(render(false)).toMatch(/<main .*role="alert".*合成加载失败.*重新加载页面.*返回总览/)
  expect(handoff).toHaveBeenLastCalledWith(true)
  const embedded = render(true)
  expect(embedded).not.toContain('<main')
  expect(embedded).toMatch(/role="alert".*合成加载失败.*重新加载页面.*返回总览/)
  expect(handoff).toHaveBeenLastCalledWith(false)
})

test('旧总览/时间线进入新路由；未迁书签保留完整旧哈希', () => {
  expect(resolveRootBookmark('#timeline')).toBe('/timeline')
  expect(resolveRootBookmark('#chat')).toBe('/chat')
  expect(resolveRootBookmark('#people')).toBe('/people')
  expect(resolveRootBookmark('#memory/profiles')).toBe('/memory/profiles')
  expect(resolveRootBookmark('#memory')).toBe('/memory')
  expect(resolveRootBookmark('#memory/text')).toBe('/memory/text')
  expect(resolveRootBookmark('#memory/graph')).toBe('/memory/graph')
  expect(resolveRootBookmark('#memory/transfer')).toBe('/overview')
  expect(resolveRootBookmark('#data-management')).toBe('/data-management')
  expect(resolveAuthNext('/data-management')).toBe('/data-management')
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

test('不再允许登录后跳回独立插件页面', () => {
  for (const destination of ['/extensions/demo', '/extensions/demo/notes/today']) {
    expect(resolveAuthNext(destination)).toBe('/overview')
    expect(resolveAuthNext('/auth', destination)).toBe('/overview')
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

test('基础设置仅识别画廊子页，登录回跳只保留完整的固定地址', () => {
  const router = createConsoleRouter(createMemoryHistory({ initialEntries: ['/config'] }))
  const search = (query: string) => router.matchRoutes('/config', parseConsoleSearch(query)).at(-1)?.search
  expect(search('?preview=gallery')).toMatchObject({ preview: 'gallery' })
  expect(search('?focus=chat&preview=other')).toMatchObject({ focus: 'chat', preview: undefined })
  expect(search('?preview=gallery&preview=other')).toMatchObject({ preview: undefined })
  const page = '/config?preview=gallery'
  expect(resolveAuthNext('/config', undefined, '?preview=gallery')).toBe(page)
  expect(resolveAuthNext('/auth', page)).toBe(page)
  expect(resolveAuthNext('/config', undefined, '?focus=chat')).toBe('/config')
  for (const suffix of ['#fragment', '&next=//example.invalid', '/other']) {
    expect(resolveAuthNext('/auth', page + suffix)).toBe('/overview')
  }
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

test('导航意图延迟加载页面代码，等待页面仅显示共享加载点', () => {
  const router = createConsoleRouter(createMemoryHistory({ initialEntries: ['/overview'] }))
  expect(router.options.defaultPreload).toBe('intent')
  expect(router.options.defaultPreloadDelay).toBe(80)
  const Pending = router.options.defaultPendingComponent!
  const html = renderToStaticMarkup(<PageFrame><Pending /></PageFrame>)
  expect(html).toContain('class="ui-loading-dots"')
  expect(html).not.toContain('<main')
})

test('预载导航仅缓存目标模块，不启动数据读取或切换页面', async () => {
  const fetch = vi.fn()
  vi.stubGlobal('fetch', fetch)
  const router = createConsoleRouter(createMemoryHistory({ initialEntries: ['/overview'] }))
  const matches = await router.preloadRoute({ to: '/models' })
  const target = matches!.at(-1)!
  expect(router.getMatch(target.id)).toMatchObject({ pathname: '/models', status: 'success' })
  expect(router.state.location.pathname).toBe('/overview')
  expect(fetch).not.toHaveBeenCalled()
})
