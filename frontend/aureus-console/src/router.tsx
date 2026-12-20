import {
  createRootRoute, createRoute, createRouter, lazyRouteComponent, Link, Navigate, Outlet,
  useRouter, type ErrorComponentProps, type RouterHistory,
} from '@tanstack/react-router'
import { ConsoleShell, WaitStatus } from './Shell'
import { refreshAuth, useAuth } from './lib/auth'
import { useStartupPage } from './lib/startup'
import { isExtensionDestination, isLearningDestination, parseConsoleDestination, resolveAuthNext, type ConsoleDestination } from './lib/bookmarks'
import { PluginRuntimeProvider } from './plugins/PluginRuntime'
import { GRAPH_MEMORY_PATH, MEMORY_FLOW_PATH, MEMORY_HOME_PATH, MEMORY_INSPECTION_PATH, MEMORY_OPERATIONS_PATH, MEMORY_TRANSFER_PATH, PICTURE_MEMORY_PATH, PROFILE_MAINTENANCE_PATH, TEXT_MEMORY_PATH } from './routes/memory/paths'
import { MONITOR_LOGS_PATH, MONITOR_STATUS_PATH } from './routes/monitor/paths'
import type { PageFrameProps } from './ui/PageFrame'
import { parseConsoleSearch, stringifyConsoleSearch, validateLearningSearch } from './routes/learning/learning-search'

declare module '@tanstack/react-router' {
  interface StaticDataRouteOption { layout?: Pick<PageFrameProps, 'width' | 'bleed'> }
}

const wideLayout = { layout: { width: 'wide' } } as const
const bleedLayout = { layout: { width: 'full', bleed: true } } as const

function PendingPage() {
  return <p className="console-notice" role="status">正在打开页面…</p>
}

function RouteError({ error }: ErrorComponentProps) {
  const ref = useStartupPage()
  return <section ref={ref} className="console-auth-card" role="alert">
    <h1>无法打开页面</h1>
    <p>{error.message}</p>
    <button type="button" onClick={() => location.reload()}>重新加载页面</button>
    <Link to="/overview">返回总览</Link>
  </section>
}

function NotFoundPage() {
  const ref = useStartupPage()
  return <main ref={ref} className="console-auth-card">
    <h1>找不到这个页面</h1>
    <Link to="/overview">返回总览</Link>
  </main>
}

function RootLayout() {
  const state = useAuth()
  const ref = useStartupPage(state.mode === 'shutdown')
  if (state.mode === 'shutdown') {
    return <main ref={ref} className="console-auth-card"><h1>Aureus 已退出</h1><p>可以关闭这个标签页。</p></main>
  }
  return <Outlet />
}

function AuthProblem() {
  const state = useAuth()
  const ref = useStartupPage(state.mode === 'error')
  if (state.mode === 'error') return <section ref={ref} role="alert">
    <h1>无法检查登录状态</h1>
    <p>{state.error.message}</p>
    <button type="button" onClick={() => void refreshAuth()}>重试</button>
  </section>
  return <PendingPage />
}

function ProtectedLayout() {
  const state = useAuth()
  const router = useRouter()
  if (state.mode === 'ready') return <PluginRuntimeProvider><ConsoleShell /></PluginRuntimeProvider>
  if (state.mode === 'change' || state.mode === 'login') {
    const next = resolveAuthNext(router.latestLocation.pathname, router.latestLocation.search.next, router.latestLocation.searchStr)
    return <Navigate to="/auth" search={{ next }} replace />
  }
  return <main className="console-auth-card"><AuthProblem /></main>
}

function AuthLayout() {
  const state = useAuth()
  const { next } = authRoute.useSearch()
  if (state.mode === 'ready') {
    if (isExtensionDestination(next)) return <Navigate to="/extensions/$" params={{ _splat: next.slice('/extensions/'.length) }} replace />
    if (isLearningDestination(next)) return <Navigate to="/learning" search={validateLearningSearch(parseConsoleSearch(next.slice('/learning'.length)))} replace />
    return <Navigate to={next ?? '/overview'} replace />
  }
  return <main className="console-auth">
    <WaitStatus />
    {state.mode === 'login' || state.mode === 'change' ? <Outlet /> : <AuthProblem />}
  </main>
}

const rootRoute = createRootRoute({ component: RootLayout, notFoundComponent: NotFoundPage })
const authRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: '/auth',
  validateSearch: (search: Record<string, unknown>): { next?: ConsoleDestination } => ({
    next: parseConsoleDestination(search.next),
  }),
  component: AuthLayout,
})
const authFormRoute = createRoute({
  getParentRoute: () => authRoute,
  path: '/',
  component: lazyRouteComponent(() => import('./routes/auth')),
})
const protectedRoute = createRoute({ getParentRoute: () => rootRoute, id: 'console', component: ProtectedLayout })
const overviewRoute = createRoute({
  getParentRoute: () => protectedRoute,
  path: '/overview',
  component: lazyRouteComponent(() => import('./routes/overview')),
})
const timelineRoute = createRoute({
  getParentRoute: () => protectedRoute,
  path: '/timeline',
  staticData: bleedLayout,
  component: lazyRouteComponent(() => import('./routes/timeline')),
})
const chatRoute = createRoute({
  getParentRoute: () => protectedRoute,
  path: '/chat',
  staticData: bleedLayout,
  component: lazyRouteComponent(() => import('./routes/chat')),
})
const peopleRoute = createRoute({
  getParentRoute: () => protectedRoute,
  path: '/people',
  validateSearch: (search: Record<string, unknown>): { peopleTab?: string } => ({
    ...search, peopleTab: ['special', 'robots', 'others'].includes(String(search.peopleTab)) ? String(search.peopleTab) : undefined,
  }),
  component: lazyRouteComponent(() => import('./routes/people')),
})
const memoryWorkbenchRoute = createRoute({
  getParentRoute: () => protectedRoute,
  id: 'memory-workbench',
  component: lazyRouteComponent(() => import('./routes/memory/memory-page')),
})
const profilesRoute = createRoute({
  getParentRoute: () => memoryWorkbenchRoute,
  path: PROFILE_MAINTENANCE_PATH,
  staticData: wideLayout,
  component: lazyRouteComponent(() => import('./routes/memory/profiles')),
})
const memoryHomeRoute = createRoute({
  getParentRoute: () => memoryWorkbenchRoute,
  path: MEMORY_HOME_PATH,
  staticData: wideLayout,
  component: lazyRouteComponent(() => import('./routes/memory/home')),
})
const picturesRoute = createRoute({
  getParentRoute: () => memoryWorkbenchRoute,
  path: PICTURE_MEMORY_PATH,
  staticData: wideLayout,
  component: lazyRouteComponent(() => import('./routes/memory/pictures')),
})
const memoryTextRoute = createRoute({
  getParentRoute: () => memoryWorkbenchRoute,
  path: TEXT_MEMORY_PATH,
  staticData: wideLayout,
  component: lazyRouteComponent(() => import('./routes/memory/text-route')),
})
const memoryGraphRoute = createRoute({
  getParentRoute: () => memoryWorkbenchRoute,
  path: GRAPH_MEMORY_PATH,
  staticData: wideLayout,
  component: lazyRouteComponent(() => import('./routes/memory/graph-route')),
})
const memoryTransferRoute = createRoute({
  getParentRoute: () => memoryWorkbenchRoute,
  path: MEMORY_TRANSFER_PATH,
  staticData: wideLayout,
  component: lazyRouteComponent(() => import('./routes/memory/transfer')),
})
const memoryFlowRoute = createRoute({
  getParentRoute: () => memoryWorkbenchRoute,
  path: MEMORY_FLOW_PATH,
  staticData: wideLayout,
  component: lazyRouteComponent(() => import('./routes/memory/flow')),
})
const memoryOperationsRoute = createRoute({
  getParentRoute: () => protectedRoute,
  path: MEMORY_OPERATIONS_PATH,
  staticData: wideLayout,
  component: () => <Navigate to={TEXT_MEMORY_PATH} replace />,
})
const memoryInspectionRoute = createRoute({
  getParentRoute: () => protectedRoute,
  path: MEMORY_INSPECTION_PATH,
  staticData: wideLayout,
  component: () => <Navigate to={TEXT_MEMORY_PATH} replace />,
})
// Monitor status and logs share a persistent workbench shell and single lazy chunk.
const monitorWorkbenchRoute = createRoute({
  getParentRoute: () => protectedRoute,
  id: 'monitor-workbench',
  component: lazyRouteComponent(() => import('./routes/monitor')),
})
const monitorRoute = createRoute({
  getParentRoute: () => monitorWorkbenchRoute,
  path: MONITOR_STATUS_PATH,
  staticData: wideLayout,
  component: lazyRouteComponent(() => import('./routes/monitor'), 'StatusPanel'),
})
const monitorLogsRoute = createRoute({
  getParentRoute: () => monitorWorkbenchRoute,
  path: MONITOR_LOGS_PATH,
  staticData: wideLayout,
  component: lazyRouteComponent(() => import('./routes/monitor'), 'LogsPanel'),
})
const inboxRoute = createRoute({
  getParentRoute: () => protectedRoute,
  path: '/inbox',
  validateSearch: (search: Record<string, unknown>): { platformSetting?: string } =>
    typeof search.platformSetting === 'string' ? { platformSetting: search.platformSetting } : {},
  staticData: wideLayout,
  component: lazyRouteComponent(() => import('./routes/inbox'), 'InboxBrowserCandidate'),
})
const configRoute = createRoute({
  getParentRoute: () => protectedRoute,
  path: '/config',
  validateSearch: (search: Record<string, unknown>): { focus?: string } =>
    typeof search.focus === 'string' ? { focus: search.focus } : {},
  component: lazyRouteComponent(() => import('./routes/config')),
})
const personaRoute = createRoute({
  getParentRoute: () => protectedRoute,
  path: '/persona',
  component: lazyRouteComponent(() => import('./routes/persona')),
})
const keysRoute = createRoute({
  getParentRoute: () => protectedRoute,
  path: '/keys',
  component: lazyRouteComponent(() => import('./routes/keys')),
})
const promptsRoute = createRoute({
  getParentRoute: () => protectedRoute,
  path: '/prompts',
  staticData: wideLayout,
  component: lazyRouteComponent(() => import('./routes/prompts')),
})
const modelsRoute = createRoute({
  getParentRoute: () => protectedRoute,
  path: '/models',
  staticData: wideLayout,
  component: lazyRouteComponent(() => import('./routes/models')),
})
const organsRoute = createRoute({
  getParentRoute: () => protectedRoute,
  path: '/organs',
  staticData: wideLayout,
  component: lazyRouteComponent(() => import('./routes/organs')),
})
const learningRoute = createRoute({
  getParentRoute: () => protectedRoute,
  path: '/learning',
  validateSearch: validateLearningSearch,
  staticData: wideLayout,
  component: lazyRouteComponent(() => import('./routes/learning')),
})
const pluginsRoute = createRoute({
  getParentRoute: () => protectedRoute,
  path: '/plugins',
  component: lazyRouteComponent(() => import('./routes/plugins')),
})
const pluginExtensionRoute = createRoute({
  getParentRoute: () => protectedRoute,
  path: '/extensions/$',
  component: lazyRouteComponent(() => import('./routes/plugins/extension')),
})
const indexRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: '/',
  component: () => <Navigate to="/overview" replace />,
})

export function createConsoleRouter(history?: RouterHistory) {
  return createRouter({
    routeTree: rootRoute.addChildren([indexRoute, authRoute.addChildren([authFormRoute]), protectedRoute.addChildren([
      overviewRoute, timelineRoute, chatRoute, peopleRoute,
      memoryWorkbenchRoute.addChildren([
        profilesRoute, memoryHomeRoute, picturesRoute, memoryTextRoute, memoryGraphRoute, memoryTransferRoute, memoryFlowRoute,
      ]),
      memoryOperationsRoute, memoryInspectionRoute,
      monitorWorkbenchRoute.addChildren([monitorRoute, monitorLogsRoute]), inboxRoute, configRoute, personaRoute, keysRoute, promptsRoute, modelsRoute, organsRoute, learningRoute, pluginsRoute, pluginExtensionRoute,
    ])]),
    history,
    parseSearch: parseConsoleSearch,
    stringifySearch: stringifyConsoleSearch,
    defaultPendingComponent: PendingPage,
    defaultPendingMinMs: 0,
    defaultErrorComponent: RouteError,
  })
}

declare module '@tanstack/react-router' {
  interface Register { router: ReturnType<typeof createConsoleRouter> }
}
