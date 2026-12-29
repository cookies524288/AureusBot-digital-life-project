import { afterEach, expect, test, vi } from 'vitest'

import {
  permanentlyRemove, browseText, changeLifecycle, displayText, isGuided, previewLifecycle, readSummary, setTextRemoved,
  memoryLabel, readableText, sourceKey, updateText, writeMemory, categories, type MemorySource, type TextMemory,
} from './text-data'

afterEach(() => { vi.unstubAllGlobals() })
const source: MemorySource = { instance: 'synthetic', role: 'memory', table: 'paragraphs', key: [7, { hash: 'reference' }] }
const item: TextMemory = { kind: 'history', entry_id: 7, source, text: '原文', labels: ['paragraphs'],
  is_enabled: true, is_removed: false, is_recallable: true }

test('经历按原始来源和亲历标记分开，知识与事实保留原分类', () => {
  const episode: TextMemory = { ...item, labels: ['episodes'] }
  expect(memoryLabel(episode)).toBe('导入经历')
  expect(memoryLabel({ ...episode, kind: 'live' })).toBe('本地经历')
  expect(memoryLabel({ ...episode, kind: 'live', lived_episode: true })).toBe('亲历事件')
  expect(memoryLabel({ ...episode, lived_episode: true })).toBe('导入经历')
  expect(memoryLabel(item)).toBe('段落')
})

function transport() {
  const fetch = vi.fn().mockImplementation(async () => new Response(JSON.stringify({ ok: true }), { status: 200 }))
  vi.stubGlobal('fetch', fetch)
  return fetch
}

test('文字记忆按实际召回状态筛选，已移除记录单独查询', async () => {
  const fetch = transport()
  const signal = new AbortController().signal
  const selected = { search: ' 原文 ', category: '', page: 1, scope: 'enabled' } as const
  await browseText(selected, signal)
  const params = () => new URL(fetch.mock.lastCall![0], 'http://localhost').searchParams
  expect(Object.fromEntries(params())).toEqual({ q: '原文', kind: 'all', category: '', recall: 'enabled', removed: 'false', offset: '12', limit: '12' })
  expect(fetch.mock.lastCall![1].signal).toBe(signal)
  await browseText({ ...selected, scope: 'disabled' }, signal)
  expect(params().get('recall')).toBe('disabled')
  expect(params().get('removed')).toBe('false')
  await browseText({ ...selected, scope: 'all', category: 'fact_claims' }, signal)
  expect(params().get('recall')).toBe('')
  expect(params().get('removed')).toBe('false')
  expect(params().get('category')).toBe('fact_claims')
  await browseText({ ...selected, scope: 'removed' }, signal)
  expect(params().get('recall')).toBe('')
  expect(params().get('removed')).toBe('true')
  expect(params().get('recoverable_only')).toBe('true')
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

test('只有事实隐藏单独出现的哈希，保留其他原文', () => {
  const hash = 'a'.repeat(32)
  expect(readableText(`  ${hash}  `, 'fact_claims')).toBe('')
  expect(readableText(`statement:${hash}: ${hash}`, 'fact_claims')).toBe('')
  expect(readableText(`这段文字包含 ${hash}`, 'fact_claims')).toBe(`这段文字包含 ${hash}`)
  expect(readableText(hash, 'paragraphs')).toBe(hash)
  expect(readableText('1'.repeat(32), 'episodes')).toBe('1'.repeat(32))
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


test('旧版移除仍走可逆接口', async () => {
  const fetch = transport()
  const signal = new AbortController().signal
  expect(Object.keys(categories)).toEqual(['paragraphs', 'episodes', 'fact_claims'])
  await writeMemory(item, 'disable', signal)
  expect(JSON.parse(fetch.mock.lastCall![1].body)).toEqual({kind: 'history', entry_id: 7, is_enabled: false})
  await writeMemory(item, 'remove', signal)
  expect(fetch.mock.lastCall![0]).toBe('/api/resources/memory/batch')
  fetch.mockResolvedValueOnce(new Response(JSON.stringify({plan_id: 'plan'})))
  const fact = {...item, source: {...source, table: 'fact_claims'}}
  await writeMemory(fact, 'correct', signal, '已修订事实')
  expect(fetch.mock.calls.at(-2)![0]).toBe('/api/resources/memory/maintenance/preview')
  expect(fetch.mock.lastCall![0]).toBe('/api/resources/memory/maintenance/plan/apply')
})

test('永久移除使用单独的请求，核对数量与版本，不降级调用旧接口', async () => {
  const fetch = transport()
  const signal = new AbortController().signal
  await expect(permanentlyRemove([item], signal)).rejects.toThrow('重新核对')
  const versioned = { ...item, removal_version: 'a'.repeat(64) }
  await expect(permanentlyRemove([{ ...versioned, is_protected: true }], signal)).rejects.toThrow('重新核对')
  expect(fetch).not.toHaveBeenCalled()
  fetch.mockResolvedValueOnce(new Response(JSON.stringify({changed: 2})))
  await permanentlyRemove([versioned, { ...versioned, entry_id: 8 }], signal)
  expect(fetch.mock.lastCall![0]).toBe('/api/resources/memory/permanent-removal')
  expect(fetch.mock.lastCall![1].method).toBe('POST')
  expect(JSON.parse(fetch.mock.lastCall![1].body)).toEqual({
    action: 'permanently_remove', confirmed_count: 2,
    targets: [7, 8].map(entry_id => ({ kind: 'history', entry_id, removal_version: versioned.removal_version })),
  })
  await expect(permanentlyRemove([versioned], signal)).rejects.toThrow('移除数量不符')
  expect(fetch).toHaveBeenCalledTimes(2)
})

test('运行时段落走生命周期维护', async () => {
  const fetch = transport()
  const signal = new AbortController().signal
  const paragraph: TextMemory = {...item, kind: 'summary_delta', source: {...source, table: 'summary_deltas'}}
  expect(isGuided(paragraph)).toBe(true)
  fetch.mockResolvedValueOnce(new Response(JSON.stringify({plan_id: 'runtime'})))
  await writeMemory(paragraph, 'disable', signal)
  expect(JSON.parse(fetch.mock.calls.at(-2)![1].body).action).toBe('disable')
  expect(fetch.mock.lastCall![0]).toBe('/api/resources/memory/maintenance/runtime/apply')
})
