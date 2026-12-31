import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test, vi } from 'vitest'

import { Pager, pagerTarget } from './Pager'

test('Pager 在已知总页数模式下渲染页码与边界禁用状态', () => {
  const first = renderToStaticMarkup(<Pager page={1} totalPages={5} onPageChange={vi.fn()} />)
  expect(first).toContain('第 1 / 5 页')
  expect(first).toMatch(/<button[^>]*aria-label="上一页"[^>]*disabled=""[^>]*><span data-button-face=""><svg/)
  expect(first).toMatch(/<button(?![^>]*disabled)[^>]*aria-label="下一页"[^>]*><span data-button-face=""><svg/)

  const last = renderToStaticMarkup(<Pager page={5} totalPages={5} onPageChange={vi.fn()} />)
  expect(last).toContain('第 5 / 5 页')
  expect(last).toMatch(/<button[^>]*aria-label="下一页"[^>]*disabled=""[^>]*><span data-button-face=""><svg/)
})

test('翻页等待期间保留可聚焦的翻页按钮和只读跳页输入', () => {
  const html = renderToStaticMarkup(<Pager page={9} totalPages={10} jumpLabel="跳转" disabled onPageChange={vi.fn()} />)
  expect(html.match(/aria-disabled="true"/g)).toHaveLength(3)
  expect(html).not.toContain(' disabled=""')
  expect(html).toContain('readOnly=""')
  expect(html).toContain('第 9 / 10 页')
})

test('Pager 支持游标模式与自定义文案', () => {
  const markup = renderToStaticMarkup(
    <Pager page={3} hasPrev hasNext={false} prevLabel="更早" nextLabel="更新" label="第 3 批" onPageChange={vi.fn()} />,
  )
  expect(markup).toContain('第 3 批')
  expect(markup).toContain('data-tooltip="更早"')
  expect(markup).toMatch(/<button[^>]*aria-label="更新"[^>]*disabled=""[^>]*><span data-button-face=""><svg/)
})

test('已知总页数的跳页表单有可读名称，并拒绝超出范围和非整数页码', () => {
  const markup = renderToStaticMarkup(<Pager page={2} totalPages={5} jumpLabel="文字记忆分页" onPageChange={vi.fn()} />)
  expect(markup).toContain('<form class="ui-pager" aria-label="文字记忆分页">')
  expect(markup).toContain('inputMode="numeric"')
  expect(markup).toContain('aria-label="跳转页码（输入后按回车）"')
  expect(pagerTarget(' 5 ', 5)).toBe(5)
  for (const invalid of ['', '0', '6', '1.2', '1e0']) expect(pagerTarget(invalid, 5)).toBeUndefined()
})

test('首次读取期间隐藏未知总页数，保留翻页按钮、页数宽度和跳页输入框', () => {
  const markup = renderToStaticMarkup(<Pager page={1} unknownPages jumpLabel="跳转" onPageChange={vi.fn()} />)
  expect(markup).toContain('第 1 / — 页')
  expect(markup).toContain('ui-pager-jump')
  expect(markup).not.toContain('data-compact')
  expect(markup.match(/aria-disabled="true"/g)).toHaveLength(3)
})
