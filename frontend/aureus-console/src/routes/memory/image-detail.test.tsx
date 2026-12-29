import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, test, vi } from 'vitest'

import { ImpactSummary } from './image-actions'
import { availableActions, RowContent } from './image-detail'
import {
  confirmChange, editObservation, imageDetail, previewChange, type Change, type DetailRow, type Impact,
} from './image-memory-data'

const row: DetailRow = {
  handle: 'noteHandle', revision: 'sourceRevision', occurrence: 'ownerHandle', occurrence_state: 'active',
  text: '合成观察', state: 'active', kind: 'model_description', conversation: '样例', sender: '测试发言者',
  observed_at: null, score: null, source: 'received', superseded_by: null, target: null, thumbnail: null,
  confirmation: 'unconfirmed',
}
const change: Change = {
  action: 'remove', handles: ['one', 'two'], expected_revision: 'assetRevision', target: 'asset_selection',
}
const impact: Impact = {
  counts: { occurrences: 2, observations: 7, links: 4, work: 1, pending_links: 0, history: 0,
    reinforcement: 2, vectors: 0, exclusions: 2, surviving_occurrences: 3, surviving_owners: 2,
    shared_files: 1, independent_targets: 4 },
  details: { dependencies: ['observations', 'links'], owner_kinds: ['package'], target_kinds: ['summary'] },
  reference: 'privateReference', revision: 'reviewRevision',
}
const signal = new AbortController().signal

afterEach(() => vi.unstubAllGlobals())

test.each(['occurrences', 'observations', 'links', 'similar'] as const)('分页读取 %s 并保留位置归属', async section => {
  const fetch = vi.fn().mockResolvedValue(Response.json({ items: [row] }))
  vi.stubGlobal('fetch', fetch)
  expect((await imageDetail('ref/path', section, 2, signal)).items).toEqual([row])
  expect(fetch.mock.calls[0][0]).toBe(`/api/resources/image-memory/items/ref%2Fpath?section=${section}&offset=10&limit=10`)
  expect(fetch.mock.calls[0][1].signal).toBe(signal)
})

test('显示来源、历史更正、未确认和画面相似度，目标正文只在重验后展示', () => {
  const render = (change: Partial<DetailRow>, section: 'observations' | 'links' | 'similar', linked = false) =>
    renderToStaticMarkup(<RowContent section={section} row={{ ...row, ...change }} linked={linked} />)
  const historic = render({ superseded_by: 'privateNewHandle' }, 'observations')
  for (const label of ['模型描述', '未经确认', '历史版本', '测试发言者', '时间未知']) expect(historic).toContain(label)
  expect(historic).not.toMatch(/Handle|Revision/)
  expect(render({ kind: 'correction', confirmation: 'confirmed' }, 'observations')).toContain('人工更正')
  const similar = render({ kind: 'image', score: 0.8173 }, 'similar')
  expect(similar).toContain('画面相似度 0.817')
  expect(similar).not.toContain('不能据此认定为同一张图')
  expect(render({ kind: 'fact', target: 'hidden' }, 'links')).not.toContain(row.text)
  expect(render({ kind: 'fact', target: 'hidden' }, 'links', true)).toContain(row.text)
})

test('已停用、混选和旧观察不会误提供操作', () => {
  const disabled = { ...row, state: 'disabled' }
  expect(availableActions('asset_selection', [])).toEqual([])
  expect(availableActions('asset_selection', [row, disabled])).toEqual(['remove'])
  expect(availableActions('occurrence', [disabled])).toEqual(['restore', 'remove'])
  expect(availableActions('link', [row])).toEqual(['disable', 'unlink'])
  expect(availableActions('link', [{ ...row, occurrence_state: 'disabled' }])).toEqual([])
  expect(availableActions('observation', [{ ...row, superseded_by: 'new' }])).toEqual([])
  expect(availableActions('observation', [row])).toEqual(['disable'])
})

test.each(['add', 'correct'] as const)('%s 绑定单次出现与版本，不自动重发冲突', async operation => {
  const edit = { occurrence: row.occurrence, observation: operation === 'correct' ? row.handle : undefined,
    operation, expected_revision: row.revision, text: '  合成更正  ' }
  const fetch = vi.fn().mockResolvedValue(Response.json({ detail: '需要重读' }, { status: 409 }))
  vi.stubGlobal('fetch', fetch)
  for (const text of [' ', '字'.repeat(2001)]) await expect(editObservation({ ...edit, text }, signal)).rejects.toThrow('2000')
  await expect(editObservation(edit, signal)).rejects.toMatchObject({ status: 409 })
  expect(fetch).toHaveBeenCalledOnce()
  expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ ...edit, text: '合成更正' })
})

test('影响清单包含保留来源和目标，缺少任何计数时不能确认', async () => {
  const html = renderToStaticMarkup(<ImpactSummary impact={impact} />)
  for (const word of ['影响范围', '出现记录', '保留的来源', '独立记忆', '记忆包', '摘要']) expect(html).toContain(word)
  expect(html).not.toContain(impact.reference)
  const fetch = vi.fn().mockResolvedValue(Response.json({ ...impact, counts: { observations: 1 } }))
  vi.stubGlobal('fetch', fetch)
  await expect(previewChange({ ...change, handles: ['one', 'one'] }, signal)).rejects.toThrow('不同')
  await expect(previewChange(change, signal)).rejects.toThrow('完整影响')
  await expect(confirmChange(change, impact, false, signal)).rejects.toThrow('单独确认')
  expect(fetch).toHaveBeenCalledOnce()
})

test.each(['disable', 'restore', 'unlink', 'remove'] as const)('%s 只提交已审阅的选择、版本和计数', async action => {
  const request: Change = action === 'unlink' ? { ...change, action, target: 'link', handles: ['link'] } : { ...change, action }
  const fetch = vi.fn().mockResolvedValueOnce(Response.json(impact))
    .mockResolvedValueOnce(Response.json({ ...impact, revision: 'done' }))
  vi.stubGlobal('fetch', fetch)
  const plan = await previewChange(request, signal)
  expect((await confirmChange(request, plan, action === 'remove', signal)).revision).toBe('done')
  expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual(request)
  expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({
    ...request, expected_revision: impact.revision, counts: impact.counts, destructive: action === 'remove', reference: impact.reference,
  })
})
