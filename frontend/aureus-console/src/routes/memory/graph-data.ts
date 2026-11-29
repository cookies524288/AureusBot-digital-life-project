import { api, apiData, ApiError, apiFailure } from '../../lib/api'

const graphEndpoint = '/api/resources/memory/graph'
export const graphPageSize = 16
export const graphAccessInterval = 5000
export const graphGrantChannel = 'memory-graph-grants'
export const graphGrantChoices = {
  entities: '实体', relations: '关系（两端也须获准）', evidence: '独立证据',
}
export type GraphCategory = keyof typeof graphGrantChoices
export interface GraphBatch { batch_id: string; instance: string; categories: GraphCategory[] }
interface GraphGrants { enabled: boolean; items: GraphBatch[] }

interface Endpoint { source: string; name: string }
export interface GraphEntity extends Endpoint { kind: 'entity'; evidence: string[] }
export interface GraphRelation {
  kind: 'relation'; source: string; predicate: string; subject: Endpoint; object: Endpoint; confidence: number; evidence: string[]
}
export type GraphItem = GraphEntity | GraphRelation
export interface GraphSelection { query: string; anchor: string | null; offset: number }
interface GraphPage { covered: boolean; items: GraphItem[]; total: number; next_offset: number | null }

async function readGraph<Data>(path: string, signal: AbortSignal) {
  signal.throwIfAborted()
  let revision: string | null = null
  const response = await api<Data>(graphEndpoint + path, {
    signal, readHeaders: headers => { revision = headers.get('X-Aureus-Graph-Revision') },
  })
  if (!response.ok) throw apiFailure(response)
  if (!response.data || !revision) throw graphChanged()
  return { data: response.data, revision }
}

function graphChanged() {
  return new ApiError(409, '图谱可见范围已变更，请重试。')
}

export async function readGraphRevision(signal: AbortSignal) {
  return (await readGraph<object>('/access', signal)).revision
}

export async function browseGraph(selection: GraphSelection, signal: AbortSignal) {
  const { query, offset, anchor } = selection
  const params = new URLSearchParams({ q: query, offset: String(offset), limit: String(graphPageSize) })
  if (anchor) params.set('neighbor_of', anchor)
  const result = await readGraph<GraphPage>(`?${params}`, signal)
  if (await readGraphRevision(signal) !== result.revision) throw graphChanged()
  return result
}

export async function readGraphDetail(source: string, revision: string, signal: AbortSignal) {
  const result = await readGraph<GraphItem>(`/detail?${new URLSearchParams({ source })}`, signal)
  const current = await readGraphRevision(signal)
  if (result.data.source !== source || result.revision !== revision || current !== revision) throw graphChanged()
  return result.data
}

export function graphLabel(item: GraphItem) {
  return item.kind === 'entity' ? `实体 · ${item.name}` : `${item.subject.name} → ${item.predicate} → ${item.object.name}`
}

const sourceTypes: Record<string, string> = { entities: '图谱实体', relations: '图谱关系', paragraphs: '情景片段', paragraph_relations: '关系证据' }

export function graphSourceLabel(source: string) {
  const [instance, , table] = JSON.parse(source) as [string, string, string, unknown[]]
  return `${instance} · ${sourceTypes[table] ?? '图谱资料'}`
}

export function pageSources(items: GraphItem[]) {
  return new Set(items.flatMap(item => item.kind === 'entity'
    ? [item.source]
    : [item.source, item.subject.source, item.object.source]))
}

export function listGraphGrants(signal: AbortSignal) {
  return apiData<GraphGrants>(`${graphEndpoint}/grants`, { signal })
}

export function saveGraphGrant(batch: string, categories: GraphCategory[], password: string, signal: AbortSignal) {
  return apiData<object>(`${graphEndpoint}/grants/${encodeURIComponent(batch)}`, {
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ categories, password }), signal,
  })
}
