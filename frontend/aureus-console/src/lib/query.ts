import { QueryCache, QueryClient, queryOptions } from '@tanstack/react-query'

import { ApiError } from './api'
import { typedGet } from './typed-api'

export const queryKeys = {
  learning: ['learning'],
  overview: ['overview'],
  timeline: ['timeline'],
  inbox: ['inbox'],
  sessionSettings: ['session-settings'],
  monitor: ['monitor'],
  config: ['config'],
  qqStatus: ['config', 'qq-status'],
  qzoneStatus: ['qzone', 'status'],
  models: ['models'],
  organs: ['organs'],
  keys: ['keys'],
  persona: ['persona'],
  prompts: ['prompts'],
  people: ['people'],
  plugins: ['plugins'],
  dataManagement: ['data-management'],
  profiles: ['memory', 'profiles'],
  pictures: ['memory', 'pictures'],
  textMemory: ['memory', 'text'],
  memoryFlow: ['memory', 'flow'],
  memoryOperations: ['memory', 'operations'],
} as const

export const memoCapacityKey = [...queryKeys.monitor, 'memo-capacity'] as const

// These reads treat missing resources as access revocation, including on the next failed retry.
export const overviewSnapshot = queryOptions({
  queryKey: [...queryKeys.overview, 'snapshot'],
  queryFn: ({ signal }) => typedGet('/api/overview', { signal }),
  meta: { clearOnNotFound: true },
})

type StatusQuery = { state: { error: Error | null } }

function canReadStatus(query: StatusQuery) {
  const error = query.state.error
  return !(error instanceof ApiError && [401, 403].includes(error.status))
}

export const platformStatusRefresh = {
  staleTime: 0,
  refetchOnWindowFocus: canReadStatus,
  refetchInterval: (query: StatusQuery): number | false => canReadStatus(query) ? 10_000 : false,
  refetchIntervalInBackground: false,
}

export function platformStatusSignal(signal: AbortSignal) {
  return AbortSignal.any([signal, AbortSignal.timeout(5_000)])
}

export const learningResourceKeys = {
  emoji: [...queryKeys.learning, 'emoji'],
  expression: [...queryKeys.learning, 'expression'],
  jargon: [...queryKeys.learning, 'jargon'],
} as const

export const coverageKeys = {
  organs: [...queryKeys.organs, 'index'],
  emoji: [...learningResourceKeys.emoji, 'coverage'],
} as const

export function createConsoleQueryClient() {
  const queryCache = new QueryCache({
    onError(error, query) {
      if (!(error instanceof ApiError) ||
          !(error.status === 403 || (error.status === 404 && query.meta?.clearOnNotFound === true))) return
      query.setState({ data: undefined, dataUpdatedAt: 0 })
      // A cached sibling page must not bypass the denial on back navigation.
      const scope = query.meta?.pageScope
      if (!scope) return
      for (const sibling of queryCache.getAll()) {
        if (sibling === query || sibling.meta?.pageScope !== scope) continue
        void sibling.cancel({ silent: true })
        sibling.setState({ data: undefined, dataUpdatedAt: 0, error, status: 'error', fetchStatus: 'idle' })
      }
    },
  })
  return new QueryClient({
    queryCache,
    defaultOptions: {
      queries: { staleTime: 30_000, retry: false, refetchOnWindowFocus: false },
      mutations: { retry: false },
    },
  })
}

export const queryClient = createConsoleQueryClient()
