import { apiData } from '../../lib/api'

export interface WorkbenchIdsStatus {
  done: number
  total: number
  finished: boolean
  error: string | null
}

export const workbenchIdsKey = ['learning', 'overview', 'workbench-ids'] as const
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
