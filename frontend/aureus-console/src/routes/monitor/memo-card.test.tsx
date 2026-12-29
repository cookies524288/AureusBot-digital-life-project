import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, test, vi } from 'vitest'

import { ICON_PATHS } from '../../ui/icons/registry'
import { MemoCard } from './memo-card'
import { createMemo, deleteMemo, memoConflict, updateMemo } from './monitor-data'

const sampleMemos = [
  { id: 3, revision: 7, content: '完善备忘录卡片排版', created_at: '2026-12-23T01:00:00Z', updated_at: '2026-12-23T02:30:00Z' },
  { id: 4, revision: 1, content: '核对旧配置迁移', created_at: '2026-12-23T01:10:00Z', updated_at: '2026-12-23T02:45:00Z' },
]

afterEach(() => { vi.unstubAllGlobals() })

test('新增只提交正文，保存和删除提交明示的版本', async () => {
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json(sampleMemos[1], { status: 201 }))
    .mockResolvedValueOnce(Response.json({ ...sampleMemos[0], revision: 8 }))
    .mockResolvedValueOnce(new Response(null, { status: 204 }))
  vi.stubGlobal('fetch', fetch)
  await createMemo(sampleMemos[1].content)
  const saved = await updateMemo(sampleMemos[0], '草稿')
  await deleteMemo(saved)
  expect(fetch.mock.calls.map(([path, options]) => [
    options.method, path, options.body && JSON.parse(options.body),
  ])).toEqual([
    ['POST', '/api/memos', { content: sampleMemos[1].content }],
    ['PATCH', '/api/memos/3', { content: '草稿', revision: 7 }],
    ['DELETE', '/api/memos/3?revision=8', undefined],
  ])
})

test.each([
  [403, { code: 'memo_revision_conflict', message: '拒绝', current: { ...sampleMemos[0], revision: 8 } }],
  [409, '备忘录未开启'],
  [409, { code: 'memo_revision_conflict', message: '缺少内容' }],
  [409, { code: 'memo_revision_conflict', message: '版本相同', current: sampleMemos[0] }],
  [409, { code: 'memo_revision_conflict', message: '另一条', current: { ...sampleMemos[1], revision: 8 } }],
] as const)('无有效冲突内容时不能替换原版本 %s %j', async (status, detail) => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ detail }, { status })))
  const failure = await deleteMemo(sampleMemos[0]).catch(error => error)
  expect(failure).toMatchObject({ status })
  expect(memoConflict(failure, sampleMemos[0])).toBeUndefined()
})

test('备忘录卡片将新增按钮放在标题栏，每条右侧对齐 edit 和 trash 图标按钮', () => {
  const markup = renderToStaticMarkup(<MemoCard memos={sampleMemos} enabled maxItems={2} overCapacity={false} />)
  expect(markup).toContain('>2 / 2</span>')
  expect(markup).not.toMatch(/aria-label="新增备忘录"[^>]*disabled/)
  expect(markup).toMatch(/<header class="ui-card-heading">.*?aria-label="新增备忘录".*?<\/header>/)
  expect(markup).toContain('data-layout="actions" aria-label="备忘录"')
  expect(markup).toMatch(/class="ui-inline"[^>]*><button[^>]*aria-label="编辑备忘录 #3"/)
  expect(markup).toContain('aria-label="编辑备忘录 #3"')
  expect(markup).toContain('aria-label="删除备忘录 #3"')
  expect(markup).toContain('aria-label="编辑备忘录 #4"')
  expect(markup).toContain('aria-label="删除备忘录 #4"')
  expect(markup).toContain(ICON_PATHS.edit)
  expect(markup).toContain(ICON_PATHS.trash)
})

test('关闭备忘录时隐藏新增、编辑与删除操作按钮', () => {
  const markup = renderToStaticMarkup(<MemoCard memos={[]} enabled={false} maxItems={20} overCapacity={false} />)
  expect(markup).not.toContain('aria-label="新增备忘录"')
  expect(markup).not.toContain('aria-label="编辑备忘录 #3"')
  expect(markup).not.toContain('aria-label="删除备忘录 #3"')
})

test('空备忘录展示紧凑空态提示', () => {
  const markup = renderToStaticMarkup(<MemoCard memos={[]} enabled maxItems={100} overCapacity={false} />)
  expect(markup).toContain('>0 / 100</span>')
  expect(markup).toContain('还没有记下备忘录。')
})

test('已有超额时保留所有行和编辑、删除操作，暂停新增并可直接定位设置', () => {
  const memos = Array.from({ length: 30 }, (_, index) => ({ ...sampleMemos[0], id: index + 1 }))
  const markup = renderToStaticMarkup(<MemoCard memos={memos} enabled maxItems={20} overCapacity />)
  expect(markup).toContain('>30 / 20</span>')
  expect(markup).toContain('暂停新增')
  expect(markup).toContain('href="/config?focus=heartbeat.memos_max_items"')
  expect(markup).toMatch(/aria-label="新增备忘录"[^>]*disabled/)
  expect(markup.match(/aria-label="编辑备忘录 #/g)).toHaveLength(30)
  expect(markup.match(/aria-label="删除备忘录 #/g)).toHaveLength(30)
  expect(markup.match(/disabled=""/g)).toHaveLength(1)
})
