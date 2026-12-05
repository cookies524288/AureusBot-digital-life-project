import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test, vi } from 'vitest'

import { Pager, pagerTarget } from './Pager'

test('Pager 在已知总页数模式下渲染页码与边界禁用状态', () => {
  const first = renderToStaticMarkup(<Pager page={1} totalPages={5} onPageChange={vi.fn()} />)
  expect(first).toContain('第 1 / 5 页')
  expect(first).toMatch(/<button[^>]*disabled=""[^>]*>上一页<\/button>/)
  expect(first).toMatch(/<button type="button" class="ui-btn">下一页<\/button>/)

  const last = renderToStaticMarkup(<Pager page={5} totalPages={5} onPageChange={vi.fn()} />)
  expect(last).toContain('第 5 / 5 页')
  expect(last).toMatch(/<button[^>]*disabled=""[^>]*>下一页<\/button>/)
})

test('Pager 支持游标模式与自定义文案', () => {
  const markup = renderToStaticMarkup(
    <Pager page={3} hasPrev hasNext={false} prevLabel="更早" nextLabel="更新" label="第 3 批" onPageChange={vi.fn()} />,
  )
  expect(markup).toContain('第 3 批')
  expect(markup).toContain('>更早<')
  expect(markup).toMatch(/<button[^>]*disabled=""[^>]*>更新<\/button>/)
})

test('已知总页数的跳页表单有可读名称，并拒绝超出范围和非整数页码', () => {
  const markup = renderToStaticMarkup(<Pager page={2} totalPages={5} jumpLabel="文字记忆分页" onPageChange={vi.fn()} />)
  expect(markup).toContain('<form class="ui-pager" aria-label="文字记忆分页">')
  expect(markup).toContain('inputMode="numeric"')
  expect(markup).toContain('aria-label="跳转页码（输入后按回车）"')
  expect(pagerTarget(' 5 ', 5)).toBe(5)
  for (const invalid of ['', '0', '6', '1.2', '1e0']) expect(pagerTarget(invalid, 5)).toBeUndefined()
})
