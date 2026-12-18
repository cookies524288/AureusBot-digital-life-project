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

export const learningResourceKeys = {
  emoji: [...queryKeys.learning, 'emoji'],
  expression: [...queryKeys.learning, 'expression'],
  jargon: [...queryKeys.learning, 'jargon'],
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
