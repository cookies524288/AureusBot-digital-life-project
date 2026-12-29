import { afterEach, expect, test, vi } from 'vitest'

import { filterTemplates, selectTemplate, writeTemplate, type PromptCatalog } from './prompt-data'

const editable = { key: 'reply_instruction', label: '发言要求', source: '合成正文', variables: ['context'], editable: true, customized: false }
const fixed = { key: 'plan_format', label: '规划格式', source: '合成格式', variables: [], editable: false, customized: false }
const catalog: PromptCatalog = { organs: { replyer: [editable.key], planner: [fixed.key] }, templates: [editable, fixed] }

afterEach(() => { vi.unstubAllGlobals() })

test('目录按名称、键和变量匹配，器官映射决定交集，原选中项不受筛选影响', () => {
  expect(filterTemplates(catalog, '', ' 发言 ')).toEqual([editable])
  expect(filterTemplates(catalog, '', ' REPLY_INSTRUCTION ')).toEqual([editable])
  expect(filterTemplates(catalog, 'replyer', 'Context')).toEqual([editable])
  expect(filterTemplates(catalog, 'planner', 'Context')).toEqual([])
  expect(filterTemplates(catalog, 'planner', '')).toEqual([fixed])
  expect(selectTemplate(catalog, fixed.key)).toBe(fixed)
  expect(selectTemplate(catalog, 'gone')).toBe(editable)
})

test('保存及恢复只写选中的模板，拒绝错误的服务端回执', async () => {
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json({ ...editable, customized: true, source: '' }))
    .mockResolvedValueOnce(Response.json(editable))
    .mockResolvedValueOnce(Response.json({ ...fixed, customized: true }))
  vi.stubGlobal('fetch', fetch)
  await writeTemplate(editable, '')
  await writeTemplate(editable, null)
  await expect(writeTemplate(editable, '另一份正文')).rejects.toThrow('未能确认')
  expect(fetch.mock.calls).toEqual([
    ['/api/prompts/reply_instruction', expect.objectContaining({ method: 'PUT', body: '{"source":""}' })],
    ['/api/prompts/reply_instruction', expect.objectContaining({ method: 'DELETE' })],
    ['/api/prompts/reply_instruction', expect.objectContaining({ method: 'PUT' })],
  ])
})
