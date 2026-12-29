import { apiData, jsonPost } from '../../lib/api'
import { auditPageSize } from './audit-data'

const endpoint = '/api/resources/memory/recall-tuning'

export interface TuningFact { key: string; text: string }
export interface TuningDraft { keywords: string; facts: TuningFact[] }
interface TuningSample { cases: { keywords: string[]; expected: string[] }[]; candidates: number[] }
interface TuningResult {
  limit: number; is_running: boolean; found_total: number; empty_cases: number; result_count_total: number
  found_delta: number; result_count_delta: number
  cases: { result_count: number; found: { key: string; rank: number }[]; missing: string[] }[]
}
interface TuningReport { running: number; saved: number; revision: string; coverage: string; results: TuningResult[] }
export interface TuningComparison { sample: TuningSample; report: TuningReport }
interface TuningReceipt { ok: boolean; saved: number; restart_required: boolean }

export function buildTuningSample(drafts: TuningDraft[], limits: string[]): TuningSample {
  const cases = drafts.map(({ keywords, facts }, index) => {
    const terms = keywords.trim().split(/\s+/).filter(Boolean)
    if (terms.length < 1 || terms.length > 3 || terms.some(term => [...term].length < 2 || [...term].length > 20)) {
      throw new Error(`样本 ${index + 1} 需要 1–3 个关键词，每个 2–20 字。`)
    }
    if (!facts.length) throw new Error(`样本 ${index + 1} 尚未选择期望资料。`)
    return { keywords: terms, expected: facts.map(fact => fact.key) }
  })
  const entries = limits.filter(Boolean)
  const candidates = entries.map(Number)
  if (!candidates.length) throw new Error('请至少填写一个候选条数。')
  if (entries.some((entry, index) => !/^\d+$/.test(entry) || candidates[index] < 1 || candidates[index] > 20)) {
    throw new Error('候选条数必须为 1–20 的整数。')
  }
  if (new Set(candidates).size !== candidates.length) throw new Error('候选条数不能重复。')
  return { cases, candidates }
}

export function browseTuningFacts(search: string, page: number, signal: AbortSignal) {
  const query = new URLSearchParams({ q: search, offset: String(page * auditPageSize), limit: String(auditPageSize) })
  return apiData<{ items: TuningFact[]; total: number }>(`${endpoint}/samples?${query}`, { signal })
}

export async function compareTuning(sample: TuningSample, signal: AbortSignal): Promise<TuningComparison> {
  return { sample, report: await apiData<TuningReport>(`${endpoint}/compare`, { ...jsonPost(sample), signal }) }
}

export async function applyTuning({ sample, report }: TuningComparison, candidate: number, signal: AbortSignal) {
  const receipt = await apiData<TuningReceipt>(`${endpoint}/apply`, { ...jsonPost({ sample, candidate, revision: report.revision }), signal })
  if (receipt.ok !== true || receipt.saved !== candidate || typeof receipt.restart_required !== 'boolean') {
    throw new Error('服务未返回有效的保存回执。')
  }
  return receipt
}
