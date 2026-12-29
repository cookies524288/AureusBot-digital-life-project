import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, expect, test, vi } from 'vitest'

import { workbenchIdsKey } from '../api'
import { WorkbenchIdStatus } from './index'
import { extractTextCandidates, importLearningCandidates, mergeCandidates, prepareLearningText } from './text-learning-data'

afterEach(() => vi.unstubAllGlobals())

test('工作台 ID 正在整理和后端错误分别可见', () => {
  const client = new QueryClient()
  const render = () => renderToStaticMarkup(createElement(QueryClientProvider, { client }, createElement(WorkbenchIdStatus)))
  client.setQueryData(workbenchIdsKey, { done: 3, total: 14, finished: false, error: null })
  expect(render()).toContain('正在整理工作台 ID（3 / 14）')
  expect(render()).toContain('value="3" max="14"')
  client.setQueryData(workbenchIdsKey, { done: 3, total: 14, finished: false, error: '整理失败' })
  expect(render()).toContain('role="alert"')
  expect(render()).toContain('整理失败')
  client.setQueryData(workbenchIdsKey, { done: 14, total: 14, finished: true, error: null })
  expect(render()).toBe('')
  client.clear()
})

test('文本学习按当前契约提交文段、候选及其选定范围', async () => {
  const fetcher = vi.fn()
    .mockResolvedValueOnce(Response.json({ chunks: ['第一段'] }))
    .mockResolvedValueOnce(Response.json({ candidates: [{ title: '情境', description: '表达', evidence: '原文' }] }))
    .mockResolvedValueOnce(Response.json({ success: true, imported_count: 1 }))
    .mockResolvedValueOnce(Response.json({ success: true, imported_count: 1 }))
  vi.stubGlobal('fetch', fetcher)
  const { chunks } = await prepareLearningText('第一段')
  const { candidates } = await extractTextCandidates('expression', chunks[0])
  await importLearningCandidates('expression', ['chat-a'], false, candidates)
  await importLearningCandidates('jargon', [], true, candidates)
  expect(fetcher.mock.calls.map(([url, init]) => [url, JSON.parse(init.body)])).toEqual([
    ['/api/webui/learning/text/prepare', { text: '第一段' }],
    ['/api/webui/learning/text/extract', { kind: 'expression', text: '第一段' }],
    ['/api/webui/expression/import', { chat_id: 'chat-a', expressions: [{ situation: '情境', style: '表达',
      content_list: '["原文"]', count: 1, last_active_time: null, create_time: null, checked: true, modified_by: 'user' }] }],
    ['/api/webui/jargon/import', { is_global: true, target_session_ids: [], conflict_strategy: 'skip',
      jargons: [{ content: '情境', meaning: '表达', count: 1, is_jargon: true, is_complete: true, is_global: true, created_by: 'MANUAL' }] }],
  ])
})

test('学习错误显示后端 detail，跨段去重保留首条证据和候选顺序', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ detail: '文段暂不可学' }, { status: 409 })))
  await expect(extractTextCandidates('jargon', '词语')).rejects.toThrow('文段暂不可学')
  const original = { title: 'Word', description: '旧义', evidence: '最初证据' }
  const duplicate = { title: ' word ', description: '新的解读' }
  const addition = { title: 'Other', description: '新义' }
  expect(mergeCandidates([original], [duplicate, addition, addition], 'jargon')).toEqual([original, addition])
  expect(mergeCandidates([original], [duplicate, addition, addition], 'expression')).toEqual([original, duplicate, addition])
})
