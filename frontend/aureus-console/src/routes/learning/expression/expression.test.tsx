import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, test, vi } from 'vitest'

import { createExpression, editExpression, expressionKey, getClusters, getMembers, getQuality, importLegacy, listExpressions, previewLegacy,
  previewQuality, saveQuality, type LegacyGroup } from './expression-api'
import { expressionPageCorrection, legacyDefaults, legacyMappings, parseSelectedPackage, readFilters, validateExpression } from './expression-data'
import { ICON_PATHS } from '../../../ui/icons/registry'
import { ExpressionDetail } from './expression-dialogs'
import * as search from '../learning-search'
import ExpressionWorkbench from './index'

test('An empty expression search keeps the heading and the editable query', () => {
  const params = new URLSearchParams({ expressionSearch: '合成查询' })
  const client = new QueryClient()
  client.setQueryData([...expressionKey, 'list', readFilters(params)], { data: [], total: 0 })
  vi.spyOn(search, 'useLearningSearchParams').mockReturnValue([params, vi.fn()])
  const html = renderToStaticMarkup(<QueryClientProvider client={client}><ExpressionWorkbench /></QueryClientProvider>)
  expect(html).toContain('没有符合条件的表达方式')
  for (const [label, icon] of [['自动学习', 'autoLearn'], ['旧版导入', 'upload']] as const) {
    const button = html.split('</button>').find(content => content.includes(`aria-label="${label}"`))
    expect(button).toContain(`<path d="${ICON_PATHS[icon]}"`)
  }
  expect(html).toContain('value="合成查询"')
  expect(html).not.toContain('可以调整范围或搜索条件')
})

test.each([true, false])('Only suggest clearing an active multiple-entry filter (%s)', multiOnly => {
  const params = new URLSearchParams({ expressionView: 'clusters', expressionClusterMulti: String(multiOnly) })
  const client = new QueryClient()
  client.setQueryData([...expressionKey, 'clusters', '', multiOnly, 1], { total_clusters: 0, index_exists: true, clusters: [] })
  vi.spyOn(search, 'useLearningSearchParams').mockReturnValue([params, vi.fn()])
  const html = renderToStaticMarkup(<QueryClientProvider client={client}><ExpressionWorkbench /></QueryClientProvider>)
  expect(html).toContain('没有匹配的表达方式簇')
  expect(html.includes('取消“仅看多条”')).toBe(multiOnly)
  expect(html).not.toContain('试试其他关键词')
})

test('表达末页清空时退回有效页，部分结果和空列表不重复切换', () => {
  const filters = readFilters(new URLSearchParams('expressionPage=3&expressionSize=10&expressionSearch=abc&expressionScope=chat:123'))
  expect(expressionPageCorrection(filters, 21)).toBeUndefined()
  expect(expressionPageCorrection(filters, 20)).toBe(2)
  expect(expressionPageCorrection(filters, 0)).toBe(1)
  expect(expressionPageCorrection({ ...filters, page: 1 }, 0)).toBeUndefined()
})

function mockApi(value: object, status = 200) {
  const request = vi.fn<(path: string, init?: RequestInit) => Promise<Response>>().mockImplementation(async () => Response.json(value, { status }))
  vi.stubGlobal('fetch', request)
  return request
}

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks() })

test('列表 URL 保存分页、排序和会话来源', async () => {
  const request = mockApi({ success: true, data: [], total: 0 })
  const filters = readFilters(new URLSearchParams({ expressionPage: '3', expressionSize: '50', expressionSearch: '甲 乙', expressionScope: 'chat:a/1', expressionSort: 'created_asc' }))
  await listExpressions(filters)
  const [path] = request.mock.calls[0]
  const url = new URL(path, 'https://local.test')
  expect(url.pathname).toBe('/api/webui/expression/list')
  expect(Object.fromEntries(url.searchParams)).toMatchObject({ page: '3', page_size: '50', search: '甲 乙', sort_by: 'created_asc', include_legacy: 'true' })
  expect(url.searchParams.get('chat_id')).toBe('a/1')
  expect(url.searchParams.has('chat_ids')).toBe(false)
})

test('obsolete group links show all chats without a source filter', async () => {
  const request = mockApi({ success: true, data: [], total: 0 })
  const filters = readFilters(new URLSearchParams({ expressionScope: 'group:2', expressionBrowse: 'group' }))
  expect(filters.scope).toBe('')
  await listExpressions(filters)
  const url = new URL(request.mock.calls[0][0], 'https://local.test')
  expect(url.searchParams.has('chat_id')).toBe(false)
  expect(url.searchParams.has('chat_ids')).toBe(false)
})

test('新增会话表达和编辑原件使用不同载荷，保留服务错误', async () => {
  const request = mockApi({ success: true })
  const body = validateExpression(' 例子 ', ' 唔 ')
  await createExpression(body, 'chat:123')
  await editExpression(5, body)
  expect(request.mock.calls.map(([url, init]) => [url, init?.method, JSON.parse(String(init?.body))])).toEqual([
    ['/api/webui/expression/', 'POST', { situation: '例子', style: '唔', chat_id: 'chat:123' }],
    ['/api/webui/expression/5', 'PATCH', { situation: '例子', style: '唔' }],
  ])
  expect(() => validateExpression(' ', '唔')).toThrow('请填写')
  mockApi({ detail: '来源由原件确定。' }, 422)
  await expect(editExpression(5, body)).rejects.toThrow('来源由原件确定。')
})

test('旧库预览保留 multipart 边界，确认沿用预览标记和来源映射', async () => {
  const request = mockApi({ success: true })
  const old: LegacyGroup = { old_chat_id: 'old', expression_count: 7, platform: null, target_id: null, chat_type: null, matched_session_id: null,
    matched_chat_name: null, matched_sessions: [{ session_id: 'a', chat_name: '甲' }, { session_id: 'b', chat_name: '乙' }] }
  const file = new File(['synthetic'], 'legacy.db')
  await previewLegacy(file)
  await importLegacy('preview-id', legacyMappings([old], legacyDefaults([old])))
  const [url, init] = request.mock.calls[0]
  expect(url).toBe('/api/webui/expression/legacy-import/preview-file')
  expect(init?.headers).toBeUndefined()
  expect((init?.body as FormData).get('file')).toBe(file)
  expect(JSON.parse(String(request.mock.calls[1][1]?.body))).toEqual({ db_path: 'preview-id', mappings: [{ old_chat_id: 'old', target_chat_id: null, target_chat_ids: ['a', 'b'] }] })
  mockApi({ detail: '上传的旧库无法读取。' }, 422)
  await expect(previewLegacy(file)).rejects.toThrow('上传的旧库无法读取。')
  expect(parseSelectedPackage('{"expressions":[{"style":"唔"}]}')).toEqual([{ style: '唔' }])
})

test('质检双阶段确认传递预览版本', async () => {
  const request = mockApi({ success: true, version: 'v1' })
  await getQuality({ page: 2, source: '群 A', status: 'rejected', start: '', end: '' }, new AbortController().signal)
  await previewQuality(2, 'rescued')
  await saveQuality(2, 'rescued', 'v1')
  expect(request.mock.calls.map(([url]) => url)).toEqual([
    '/api/resources/learning/quality?offset=20&limit=20&scope=%E7%BE%A4+A&status=rejected',
    '/api/resources/learning/quality/2', '/api/resources/learning/quality/2',
  ])
  expect(JSON.parse(String(request.mock.calls[1][1]?.body))).toEqual({ action: 'rescued' })
  expect(JSON.parse(String(request.mock.calls[2][1]?.body))).toEqual({ action: 'rescued', version: 'v1' })
})

test('expression clusters default to the full list and keep member markers out of search', async () => {
  const request = mockApi({ success: true })
  const signal = new AbortController().signal
  await getClusters('', false, 1, signal)
  await getClusters('A B', true, 2, signal)
  await getMembers({ cluster_id: 7, situation: '道别', embedding_profile_marker: 'marker', size: 2, members: [] }, 2, signal)
  expect(request.mock.calls.map(([url]) => url)).toEqual([
    '/api/webui/expression/clusters?offset=0&limit=50',
    '/api/webui/expression/clusters?search=A+B&multi_only=true&offset=50&limit=50',
    '/api/webui/expression/clusters/7/members?profile_marker=marker&offset=100&limit=100',
  ])
})

test('聚类成员通过统一编辑弹窗展示原表达和不可编辑的来源', () => {
  const client = new QueryClient()
  client.setQueryData([...expressionKey, 'detail', 3], { id: 3, situation: '原情境', style: '原说法', chat_name: '原会话', create_date: null })
  const markup = renderToStaticMarkup(<QueryClientProvider client={client}>
    <ExpressionDetail id={3} close={vi.fn()} onSaved={vi.fn()} />
  </QueryClientProvider>)
  expect(markup).toContain('编辑表达方式')
  expect(markup).toContain('原情境')
  expect(markup).toContain('原说法')
  expect(markup).toContain('原会话')
  expect(markup).not.toContain('<select')
})

test('向量状态与可删除字段沿用工作台接口，进度为直接 JSON', async () => {
  const request = mockApi({ success: true, state: 'ready', items: [{ space_id: 'not-available', can_delete: false }] })
  const signal = new AbortController().signal
  const { getSpaces, getBuildProgress, deleteSpace } = await import('./expression-api')
  await expect(getSpaces(signal)).resolves.toMatchObject({ state: 'ready', items: [{ can_delete: false }] })
  expect(request.mock.calls[0][0]).toBe('/api/webui/expression/runtime/vectors/spaces')
  const direct = mockApi({ status: 'running', completed: 2, total: 3, percent: 67 })
  await expect(getBuildProgress(signal)).resolves.toMatchObject({ status: 'running', percent: 67 })
  expect(direct.mock.calls[0][0]).toBe('/api/webui/expression/vector-build-progress')
  const del = mockApi({ success: true })
  await deleteSpace('standby/space')
  expect(del.mock.calls[0][0]).toBe('/api/webui/expression/runtime/vectors/spaces/standby%2Fspace')
  expect(del.mock.calls[0][1]?.method).toBe('DELETE')
})

test('session learning patches only the permission on the exact settings scope', async () => {
  const request = mockApi({ learning_enabled: false })
  const { saveSessionLearning } = await import('../api')
  const scope = '["web","","local","local",""]'
  await expect(saveSessionLearning(scope, false)).resolves.toEqual({ learning_enabled: false })
  const [url, init] = request.mock.calls[0]
  expect(url).toBe(`/api/sessions/${encodeURIComponent(scope)}/settings`)
  expect(init?.method).toBe('PATCH')
  expect(JSON.parse(String(init?.body))).toEqual({ learning_enabled: false })
})
