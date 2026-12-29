import { apiData, jsonPost } from '../../../lib/api'

export type LearningKind = 'expression' | 'jargon'
export type LearnedCandidate = { title: string; description: string; evidence?: string }
export type LearningTarget = { id: string; label: string }
export interface ImportReceipt {
  success: boolean
  message: string
  imported_count: number
  skipped_count: number
  failed_count: number
}

export const learningKinds: Record<LearningKind, string> = { expression: '表达方式', jargon: '黑话' }

export function prepareLearningText(text: string, signal?: AbortSignal) {
  return apiData<{ chunks: string[] }>('/api/webui/learning/text/prepare', { ...jsonPost({ text }), signal })
}

export function extractTextCandidates(kind: LearningKind, text: string, signal?: AbortSignal) {
  return apiData<{ candidates: LearnedCandidate[] }>('/api/webui/learning/text/extract', { ...jsonPost({ kind, text }), signal })
}

export async function readLearningTargets(kind: LearningKind, signal?: AbortSignal): Promise<LearningTarget[]> {
  const path = kind === 'expression' ? '/api/webui/expression/chat-targets' : '/api/webui/jargon/chats?include_empty=true'
  const { data } = await apiData<{ data: Array<{ chat_id: string; session_id: string; chat_name: string; account_id?: string }> }>(path, { signal })
  return data.map(chat => ({
    id: kind === 'expression' ? chat.chat_id : chat.session_id,
    label: chat.account_id ? `${chat.chat_name}（账号 ${chat.account_id}）` : chat.chat_name,
  }))
}

/** 候选编号供编辑及勾选使用，追加时保留已有编号。 */
export function mergeCandidates(current: LearnedCandidate[], incoming: LearnedCandidate[], kind: LearningKind) {
  const key = ({ title, description }: LearnedCandidate) => kind === 'jargon'
    ? title.trim().toLocaleLowerCase() : JSON.stringify([title.trim(), description.trim()])
  const seen = new Set(current.map(key))
  return [...current, ...incoming.filter(candidate => {
    const identity = key(candidate)
    if (seen.has(identity)) return false
    seen.add(identity)
    return true
  })]
}

export function importLearningCandidates(kind: LearningKind, targets: string[], global: boolean, candidates: LearnedCandidate[]) {
  const scope = global ? { is_global: true } : {}
  const clean = candidates.map(candidate => ({ title: candidate.title.trim(), description: candidate.description.trim(), evidence: candidate.evidence?.trim() }))
  if (!clean.length || clean.some(candidate => !candidate.title || !candidate.description)) throw new Error('请填写所选候选的内容和含义。')
  if (global ? targets.length !== 0 : !targets.length || (kind === 'expression' && targets.length !== 1)) {
    throw new Error('请选择有效的导入范围。')
  }
  const payload = kind === 'expression' ? {
    ...scope, ...(!global ? { chat_id: targets[0] } : {}),
    expressions: clean.map(candidate => ({
      situation: candidate.title, style: candidate.description,
      content_list: JSON.stringify(candidate.evidence ? [candidate.evidence] : []),
      count: 1, last_active_time: null, create_time: null, checked: true, modified_by: 'user',
    })),
  } : {
    ...scope, target_session_ids: targets, conflict_strategy: 'skip',
    jargons: clean.map(candidate => ({
      content: candidate.title, meaning: candidate.description, count: 1,
      is_jargon: true, is_complete: true, is_global: global, created_by: 'MANUAL',
    })),
  }
  return apiData<ImportReceipt>(`/api/webui/${kind}/import`, jsonPost(payload))
}
