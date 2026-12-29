import { apiData, apiFile } from '../../lib/api'

export type LanguageCorpus = 'expression' | 'jargon'
export type CorpusKind = LanguageCorpus | 'emoji'

export interface LanguagePreview { digest: string; can_save: number; can_recall: number }
interface LanguageReceipt { added: number; skipped: number; can_recall: number | null }
export interface MaterialReport {
  digest: string; added: number; registered: number; skipped: number
  capacity_blocked: number; missing_description: number
  members: { digest: string; description: string; source_license: string; bytes: number }[]
}
export interface IntegrityReport { checked: number; unavailable: number; examples: string[] }

const languagePath = (kind: LanguageCorpus) => `/api/resources/learning/package/${kind}`

async function sendPackage<Data>(kind: CorpusKind, file: File, register: boolean, signal: AbortSignal, digest?: string) {
  const params = new URLSearchParams()
  if (kind === 'emoji') params.set('register', String(register))
  if (digest) params.set('confirmed', digest)
  const path = kind === 'emoji' ? '/api/resources/emoji/materials/import' : languagePath(kind)
  return apiData<Data>(params.size ? `${path}?${params}` : path, {
    method: 'POST', body: file, headers: { 'Content-Type': 'application/json' }, signal,
  })
}

export const previewCorpus = (kind: CorpusKind, file: File, register: boolean, signal: AbortSignal) =>
  sendPackage<LanguagePreview | MaterialReport>(kind, file, register, signal)

export async function importCorpus(kind: CorpusKind, file: File, register: boolean, digest: string, signal: AbortSignal) {
  const result = await sendPackage<LanguageReceipt | MaterialReport>(kind, file, register, signal, digest)
  const receipt = kind === 'emoji' && 'registered' in result && result.digest === digest
    ? [result.added, result.skipped, result.registered]
    : kind !== 'emoji' && 'can_recall' in result
      ? [result.added, result.skipped, ...(result.can_recall === null ? [] : [result.can_recall])]
      : []
  if (!receipt.length || !receipt.every(count => Number.isSafeInteger(count) && count >= 0)) {
    throw new Error('服务未返回有效的导入回执。')
  }
  return result
}

export const exportLanguage = (kind: LanguageCorpus, signal: AbortSignal) => apiFile(languagePath(kind), { signal })

export const inspectIntegrity = (signal: AbortSignal) =>
  apiData<IntegrityReport>('/api/resources/emoji/integrity-preview', { method: 'POST', signal })
