import { queryKeys } from '../../lib/query'
import { ApiError, apiData, jsonPost } from '../../lib/api'

export interface WorkbenchIdsStatus {
  done: number
  total: number
  finished: boolean
  error: string | null
}

export interface SessionLanguageDisableResult {
  success: boolean
  scope: string
  expression_disabled_count: number
  jargon_disabled_count: number
  disabled_count: number
  message: string
}

export async function disableSessionLanguage(scope: string): Promise<SessionLanguageDisableResult> {
  const result = await apiData<SessionLanguageDisableResult>('/api/webui/session/disable-language', jsonPost({ scope }))
  if (!result.success) throw new ApiError(200, result.message ?? '停用会话表达与黑话失败。')
  return result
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
