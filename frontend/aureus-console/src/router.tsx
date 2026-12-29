import {
  createRootRoute, createRoute, createRouter, lazyRouteComponent, Navigate, Outlet,
  useRouter, type ErrorComponentProps, type RouterHistory,
} from '@tanstack/react-router'
import { ConsoleShell, WaitStatus } from './Shell'
import { refreshAuth, useAuth } from './lib/auth'
import { isExtensionDestination, isLearningDestination, parseConsoleDestination, resolveAuthNext, type ConsoleDestination } from './lib/bookmarks'
import { GRAPH_MEMORY_PATH, MEMORY_FLOW_PATH, MEMORY_HOME_PATH, MEMORY_INSPECTION_PATH, MEMORY_OPERATIONS_PATH, PICTURE_MEMORY_PATH, PROFILE_MAINTENANCE_PATH, TEXT_MEMORY_PATH } from './routes/memory/paths'
import { MONITOR_LOGS_PATH, MONITOR_STATUS_PATH } from './routes/monitor/paths'
import { IconButton } from './ui/Button'
import { Text } from './ui/Composites'
import { Destination } from './ui/NavItem'
import type { PageFrameProps } from './ui/PageFrame'
import { TaskPage } from './ui/Templates'
import { parseConsoleSearch, stringifyConsoleSearch, validateLearningSearch } from './routes/learning/learning-search'

declare module '@tanstack/react-router' {
  interface StaticDataRouteOption { layout?: Pick<PageFrameProps, 'width' | 'bleed'> & { compactLines?: boolean } }
}

function PendingPage() {
  return <TaskPage pending title="正在打开页面…" />
}

function RouteError({ error }: ErrorComponentProps) {
  return <TaskPage standalone title="无法打开页面" announcement="alert" actions={<>
    <IconButton icon="refresh" label="重新加载页面" onClick={() => location.reload()} />
    <Destination to="/overview">返回总览</Destination>
  </>}>
    <Text>{error.message}</Text>
  </TaskPage>
}

function NotFoundPage() {
  return <TaskPage standalone title="找不到这个页面" actions={<Destination to="/overview">返回总览</Destination>} />
}

function RootLayout() {
  const state = useAuth()
  if (state.mode === 'shutdown') {
    return <TaskPage standalone title="Aureus 已退出"><Text>可以关闭这个标签页。</Text></TaskPage>
  }
  if (state.mode === 'error') {
    return <TaskPage standalone title="无法检查登录状态" announcement="alert" dialogs={<WaitStatus />}
      actions={<IconButton icon="refresh" label="重试" onClick={() => void refreshAuth()} />}>
      <Text>{state.error.message}</Text>
    </TaskPage>
  }
  return <Outlet />
}

function ProtectedLayout() {
  const state = useAuth()
  const router = useRouter()
  if (state.mode === 'ready') return <ConsoleShell />
  if (state.mode === 'change' || state.mode === 'login') {
    const next = resolveAuthNext(router.latestLocation.pathname, router.latestLocation.search.next, router.latestLocation.searchStr)
    return <Navigate to="/auth" search={{ next }} replace />
  }
  return <TaskPage pending title="正在打开页面…" />
}

function AuthLayout() {
  const state = useAuth()
  const { next } = authRoute.useSearch()
  if (state.mode === 'ready') {
    if (isExtensionDestination(next)) return <Navigate to="/extensions/$" params={{ _splat: next.slice('/extensions/'.length) }} replace />
    if (isLearningDestination(next)) return <Navigate to="/learning" search={validateLearningSearch(parseConsoleSearch(next.slice('/learning'.length)))} replace />
    return <Navigate to={next ?? '/overview'} replace />
  }
  if (state.mode === 'login' || state.mode === 'change') return <Outlet />
  return <TaskPage pending title="正在打开页面…" dialogs={<WaitStatus />} />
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
  component: lazyRouteComponent(() => import('./routes/timeline')),
})
const chatRoute = createRoute({
  getParentRoute: () => protectedRoute,
  path: '/chat',
  component: lazyRouteComponent(() => import('./routes/chat')),
})
const peopleRoute = createRoute({
  getParentRoute: () => protectedRoute,
  path: '/people',
  staticData: { layout: { compactLines: true } },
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
  component: lazyRouteComponent(() => import('./routes/memory/profiles')),
})
const memoryHomeRoute = createRoute({
  getParentRoute: () => memoryWorkbenchRoute,
  path: MEMORY_HOME_PATH,
  component: lazyRouteComponent(() => import('./routes/memory/home')),
})
const picturesRoute = createRoute({
  getParentRoute: () => memoryWorkbenchRoute,
  path: PICTURE_MEMORY_PATH,
  component: lazyRouteComponent(() => import('./routes/memory/pictures')),
})
const memoryTextRoute = createRoute({
  getParentRoute: () => memoryWorkbenchRoute,
  path: TEXT_MEMORY_PATH,
  component: lazyRouteComponent(() => import('./routes/memory/text-route')),
})
const memoryGraphRoute = createRoute({
  getParentRoute: () => memoryWorkbenchRoute,
  path: GRAPH_MEMORY_PATH,
  component: lazyRouteComponent(() => import('./routes/memory/graph-route')),
})
const dataManagementRoute = createRoute({
  getParentRoute: () => protectedRoute,
  path: '/data-management',
  component: lazyRouteComponent(() => import('./routes/data-management')),
})
const memoryFlowRoute = createRoute({
  getParentRoute: () => memoryWorkbenchRoute,
  path: MEMORY_FLOW_PATH,
  component: lazyRouteComponent(() => import('./routes/memory/flow')),
})
const memoryOperationsRoute = createRoute({
  getParentRoute: () => protectedRoute,
  path: MEMORY_OPERATIONS_PATH,
  component: () => <Navigate to={TEXT_MEMORY_PATH} replace />,
})
const memoryInspectionRoute = createRoute({
  getParentRoute: () => protectedRoute,
  path: MEMORY_INSPECTION_PATH,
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
  component: lazyRouteComponent(() => import('./routes/monitor'), 'StatusPanel'),
})
const monitorLogsRoute = createRoute({
  getParentRoute: () => monitorWorkbenchRoute,
  path: MONITOR_LOGS_PATH,
  component: lazyRouteComponent(() => import('./routes/monitor'), 'LogsPanel'),
})
const inboxRoute = createRoute({
  getParentRoute: () => protectedRoute,
  path: '/inbox',
  validateSearch: (search: Record<string, unknown>): { platformSetting?: string } =>
    typeof search.platformSetting === 'string' ? { platformSetting: search.platformSetting } : {},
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
  component: lazyRouteComponent(() => import('./routes/prompts')),
})
const modelsRoute = createRoute({
  getParentRoute: () => protectedRoute,
  path: '/models',
  component: lazyRouteComponent(() => import('./routes/models')),
})
const organsRoute = createRoute({
  getParentRoute: () => protectedRoute,
  path: '/organs',
  component: lazyRouteComponent(() => import('./routes/organs')),
})
const learningRoute = createRoute({
  getParentRoute: () => protectedRoute,
  path: '/learning',
  validateSearch: validateLearningSearch,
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
        profilesRoute, memoryHomeRoute, picturesRoute, memoryTextRoute, memoryGraphRoute, memoryFlowRoute,
      ]),
      memoryOperationsRoute, memoryInspectionRoute, dataManagementRoute,
      monitorWorkbenchRoute.addChildren([monitorRoute, monitorLogsRoute]), inboxRoute, configRoute, personaRoute, keysRoute, promptsRoute, modelsRoute, organsRoute, learningRoute, pluginsRoute, pluginExtensionRoute,
    ])]),
    history,
    parseSearch: parseConsoleSearch,
    stringifySearch: stringifyConsoleSearch,
    defaultPreload: 'intent',
    defaultPreloadDelay: 80,
    defaultPendingComponent: PendingPage,
    defaultPendingMs: 0,
    defaultPendingMinMs: 0,
    defaultErrorComponent: RouteError,
  })
}

declare module '@tanstack/react-router' {
  interface Register { router: ReturnType<typeof createConsoleRouter> }
}
