import { queryKeys } from '../../lib/query'
import { apiData, ApiError, jsonPost } from '../../lib/api'

export interface WorkbenchIdsStatus {
  done: number
  total: number
  finished: boolean
  error: string | null
}

export const learningSorts = {
  time: '最近活动', time_asc: '最早活动', created: '最新创建', created_asc: '最早创建',
} as const
export type LearningSortOrder = keyof typeof learningSorts

export interface LearningChat {
  chat_name: string
  account_id?: string | null
  is_legacy?: boolean
  enable_learning?: boolean
  use_expression?: boolean
  settings_scope?: string
  learning_enabled?: boolean
}

export function saveSessionLearning(scope: string, enabled: boolean, expected?: boolean) {
  return apiData<{ learning_enabled: boolean }>(`/api/sessions/${encodeURIComponent(scope)}/settings`, {
    ...jsonPost({ learning_enabled: enabled, expected }), method: 'PATCH',
  })
}

export const workbenchIdsKey = [...queryKeys.learning, 'overview', 'workbench-ids'] as const
export const readWorkbenchIds = (signal?: AbortSignal) =>
  apiData<WorkbenchIdsStatus>('/api/webui/workbench-ids/status', { signal })

export function learningError(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

export function accessRevoked(error: unknown) {
  return error instanceof ApiError && (error.status === 401 || error.status === 403)
}
