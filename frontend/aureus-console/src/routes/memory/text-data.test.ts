import { afterEach, expect, test, vi } from 'vitest'

import {
  browseText, changeLifecycle, displayText, isGuided, previewLifecycle, readSummary, setTextRemoved,
  sourceKey, updateText, type MemorySource, type TextMemory,
} from './text-data'

afterEach(() => { vi.unstubAllGlobals() })
const source: MemorySource = { instance: 'synthetic', role: 'memory', table: 'paragraphs', key: [7, { hash: 'reference' }] }
const item: TextMemory = { kind: 'history', entry_id: 7, source, text: '原文', labels: ['paragraphs'],
  is_enabled: true, is_removed: false, is_recallable: true }

function transport() {
  const fetch = vi.fn().mockImplementation(async () => new Response(JSON.stringify({ ok: true }), { status: 200 }))
  vi.stubGlobal('fetch', fetch)
  return fetch
}

test('文字默认仅召回可用记录；停用、移除筛选精确复用统一分页目录', async () => {
  const fetch = transport()
  const signal = new AbortController().signal
  const selected = { search: ' 原文 ', category: '' as const, page: 1, showDisabled: false, removed: false }
  await browseText(selected, signal)
  const params = () => new URL(fetch.mock.lastCall![0], 'http://localhost').searchParams
  expect(Object.fromEntries(params())).toEqual({ q: '原文', kind: 'all', category: '', recall: 'enabled', removed: 'false', offset: '12', limit: '12' })
  expect(fetch.mock.lastCall![1].signal).toBe(signal)
  await browseText({ ...selected, showDisabled: true, category: 'fact_claims' }, signal)
  expect(params().get('recall')).toBe('')
  expect(params().get('category')).toBe('fact_claims')
  await browseText({ ...selected, removed: true }, signal)
  expect(params().get('recall')).toBe('')
  expect(params().get('removed')).toBe('true')
})

test('普通与原件检修走不同写接口，保留完整原主键；总结详情单独复核', async () => {
  const fetch = transport()
  const signal = new AbortController().signal
  await updateText(item, { text: '修正' }, signal)
  expect(fetch.mock.lastCall![0]).toBe('/api/resources/memory')
  expect(fetch.mock.lastCall![1].method).toBe('PATCH')
  expect(JSON.parse(fetch.mock.lastCall![1].body)).toEqual({ kind: 'history', entry_id: 7, text: '修正' })
  await setTextRemoved([item], true, signal)
  expect(fetch.mock.lastCall![0]).toBe('/api/resources/memory/batch')
  expect(JSON.parse(fetch.mock.lastCall![1].body)).toEqual({ removed: true, targets: [{ kind: 'history', entry_id: 7 }] })
  await previewLifecycle(source, 'correct', '修正', signal)
  expect(JSON.parse(fetch.mock.lastCall![1].body)).toEqual({ source: JSON.stringify(['synthetic', 'memory', 'paragraphs', [7, { hash: 'reference' }]]), action: 'correct', text: '修正' })
  await changeLifecycle('plan/7', 'undo', signal)
  expect(fetch.mock.lastCall![0]).toBe('/api/resources/memory/maintenance/plan%2F7/undo')
  await readSummary(source, signal)
  expect(new URL(fetch.mock.lastCall![0], 'http://localhost').searchParams.get('source')).toBe(sourceKey(source))
})

test('展示去来源前缀但不篡改原文；事实、关系、情景和会话事实必须走原件检修', () => {
  const original = `paragraph:${'a'.repeat(32)}: 正文`
  expect(displayText(original)).toBe('正文')
  expect(original).toContain('paragraph:')
  expect(isGuided(item)).toBe(false)
  for (const table of ['fact_claims', 'relations', 'episodes']) {
    expect(isGuided({ ...item, source: { ...source, table } })).toBe(true)
  }
  expect(isGuided({ ...item, kind: 'summary' })).toBe(true)
})
