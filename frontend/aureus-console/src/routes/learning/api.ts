import { queryKeys } from '../../lib/query'
import { apiData, jsonPost } from '../../lib/api'

export interface WorkbenchIdsStatus {
  done: number
  total: number
  finished: boolean
  error: string | null
}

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

export function saveLearningFile(filename: string, data: Blob) {
  const url = URL.createObjectURL(data)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  URL.revokeObjectURL(url)
}
