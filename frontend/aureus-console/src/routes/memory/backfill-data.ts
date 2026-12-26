import type { components } from '../../lib/generated/api-types'
import { typedGet, typedPost } from '../../lib/typed-api'

export type HistorySelection = components['schemas']['Selection']
export type HistoryPlan = components['schemas']['HistoryPlan']
export type HistoryJob = components['schemas']['HistoryJob']
export type HistoryChange = { action: 'start'; plan: HistoryPlan }
  | { action: 'pause' | 'resume' | 'cancel'; job: HistoryJob }

const path = '/api/resources/memory/backfill/preview'
export const historyPageSize = 20

export function readHistory(signal: AbortSignal) {
  return typedGet('/api/resources/memory/work', { query: { limit: 1, include_history: true }, signal })
}

export function selectionProblem(selection: HistorySelection) {
  if (selection.mode !== 'selected') return
  const { person, conversation, from_date, before_date } = selection
  if (!(person?.trim() || conversation || from_date || before_date)) return '至少指定人物、会话或日期中的一项。'
  if (from_date && before_date && from_date >= before_date) return '截止日期须晚于起始日期。'
}

export async function previewHistory(selection: HistorySelection, signal: AbortSignal): Promise<HistoryPlan> {
  const problem = selectionProblem(selection)
  if (problem) throw new Error(problem)
  const body = selection.mode === 'selected' ? {
    mode: selection.mode, person: selection.person?.trim() || undefined, conversation: selection.conversation || undefined,
    from_date: selection.from_date || undefined, before_date: selection.before_date || undefined,
  } : { mode: selection.mode }
  const result = await typedPost(path, body, { signal })
  if (!('eligible' in result) || result.mode !== selection.mode || result.offset !== 0 || !result.reference) {
    throw new Error('未收到有效的历史范围，请重新预览。')
  }
  return result
}

export async function pageHistory(plan: HistoryPlan, page: number, signal: AbortSignal) {
  const offset = (page - 1) * historyPageSize
  const result = await typedPost(path, { reference: plan.reference, offset }, { signal })
  if (result.reference !== plan.reference || result.offset !== offset || 'eligible' in result) {
    throw new Error('历史范围已变化，请重新预览。')
  }
  return { ...plan, offset, bounds: result.bounds }
}

export async function changeHistory(change: HistoryChange, signal: AbortSignal) {
  const problem = '未收到有效的操作回执，请先刷新进度。'
  if (change.action === 'start') {
    const { reference, eligible, mode } = change.plan
    if (!eligible) throw new Error('没有可整理的消息。')
    const result = await typedPost('/api/resources/memory/backfill/start', { reference, confirmed_count: eligible }, { signal })
    if (!result.key || result.mode !== mode || !(result.revision > 0)) throw new Error(problem)
    return result
  }
  const { action, job } = change
  const result = await typedPost('/api/resources/memory/backfill/{id}/{action}',
    { revision: job.revision }, { path: { id: job.key, action }, signal })
  const expected = { pause: 'paused', resume: 'running', cancel: 'cancelled' }
  if (result.key !== job.key || !(result.revision > job.revision) || result.state !== expected[action]) throw new Error(problem)
  return result
}
