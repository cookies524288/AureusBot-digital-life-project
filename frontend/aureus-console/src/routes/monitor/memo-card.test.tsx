import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { ICON_PATHS } from '../../ui/icons/registry'
import { MemoCard } from './memo-card'

const sampleMemos = [
  { id: 3, content: '完善备忘录卡片排版', created_at: '2026-12-23T01:00:00Z', updated_at: '2026-12-23T02:30:00Z' },
  { id: 4, content: '核对旧配置迁移', created_at: '2026-12-23T01:10:00Z', updated_at: '2026-12-23T02:45:00Z' },
]

test('备忘录卡片将新增按钮放在标题栏，每条右侧对齐 edit 和 trash 图标按钮', () => {
  const markup = renderToStaticMarkup(<MemoCard memos={sampleMemos} enabled />)
  expect(markup).toContain('备忘录 · 2')
  expect(markup).toMatch(/<header class="monitor-card-bar">.*?aria-label="新增备忘录".*?<\/header>/)
  expect(markup).toContain('class="monitor-memo-list"')
  expect(markup).toContain('class="monitor-memo-actions"')
  expect(markup).toContain('aria-label="编辑备忘录 #3"')
  expect(markup).toContain('aria-label="删除备忘录 #3"')
  expect(markup).toContain('aria-label="编辑备忘录 #4"')
  expect(markup).toContain('aria-label="删除备忘录 #4"')
  expect(markup).toContain(ICON_PATHS.edit)
  expect(markup).toContain(ICON_PATHS.trash)
})

test('关闭备忘录时隐藏新增、编辑与删除操作按钮', () => {
  const markup = renderToStaticMarkup(<MemoCard memos={sampleMemos} enabled={false} />)
  expect(markup).not.toContain('aria-label="新增备忘录"')
  expect(markup).not.toContain('aria-label="编辑备忘录 #3"')
  expect(markup).not.toContain('aria-label="删除备忘录 #3"')
})

test('空备忘录展示紧凑空态提示', () => {
  const markup = renderToStaticMarkup(<MemoCard memos={[]} enabled />)
  expect(markup).toContain('备忘录 · 0')
  expect(markup).toContain('还没有记下备忘录。')
})
