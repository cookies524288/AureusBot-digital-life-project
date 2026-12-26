import { QueryCache, QueryClient } from '@tanstack/react-query'

import { ApiError } from './api'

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
  profiles: ['memory', 'profiles'],
  pictures: ['memory', 'pictures'],
  textMemory: ['memory', 'text'],
  memoryFlow: ['memory', 'flow'],
  memoryOperations: ['memory', 'operations'],
} as const

export const memoCapacityKey = [...queryKeys.monitor, 'memo-capacity'] as const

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
  return new QueryClient({
    queryCache: new QueryCache({
      onError(error, query) {
        if (error instanceof ApiError && error.status === 403) {
          query.setState({ data: undefined, dataUpdatedAt: 0 })
        }
      },
    }),
    defaultOptions: {
      queries: { staleTime: 30_000, retry: false, refetchOnWindowFocus: false },
      mutations: { retry: false },
    },
  })
}

export const queryClient = createConsoleQueryClient()
