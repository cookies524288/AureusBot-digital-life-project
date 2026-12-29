import { createRef } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test, vi } from 'vitest'

import { FileSelection, Form, SearchForm } from './Forms'
import { MediaBrowser, MediaCard, MediaGrid, MediaPager, mediaPageLayout } from './MediaGrid'

test('media capacity uses actual rendered columns and whole rows, bounded for large and short grids', () => {
  expect(mediaPageLayout(2, 400, 126, 8)).toEqual({ rows: 3, capacity: 6 })
  expect(mediaPageLayout(1, 100, 176, 8)).toEqual({ rows: 1, capacity: 1 })
  expect(mediaPageLayout(31, 3000, 88, 8).capacity).toBe(100)
})

test('media browser names the grid, exposes dialog triggers and reserves a noninteractable pager', () => {
  const markup = renderToStaticMarkup(<MediaBrowser label="目录">
    <MediaGrid grid={createRef()} label="图片列表" size="medium" busy>
      <MediaCard title="样片" onOpen={vi.fn()} preview="暂无" />
    </MediaGrid>
    <MediaPager visible={false}>下一页</MediaPager>
  </MediaBrowser>)
  for (const expected of ['aria-label="图片列表"', 'data-size="medium"', 'aria-busy="true"', 'aria-label="样片"',
    'aria-haspopup="dialog"', 'inert=""', '下一页']) expect(markup).toContain(expected)
})

test('search and edit forms expose separate landmarks and retain native file selection semantics', () => {
  const markup = renderToStaticMarkup(<>
    <Form label="导入" onSubmit={vi.fn()}>
      <FileSelection label="选择文件" fileName="样本.csv" disabled accept=".csv" onChoose={vi.fn()} />
    </Form>
    <SearchForm label="查询" onSubmit={vi.fn()}>搜索</SearchForm>
  </>)
  expect(markup.match(/<form /g)).toHaveLength(2)
  expect(markup.match(/role="search"/g)).toHaveLength(1)
  for (const expected of ['aria-label="查询"', 'aria-label="导入"', 'type="file"', 'accept=".csv"', 'disabled=""',
    'aria-label="选择文件"', '样本.csv']) expect(markup).toContain(expected)
})

test('权限复核由列表统一播报，各张卡片只保留禁用的外框', () => {
  const markup = renderToStaticMarkup(<MediaCard title="样片" onOpen={vi.fn()} preview="缩略图" checking />)
  expect(markup).toContain('aria-label="正在核对图片权限"')
  expect(markup).toContain('disabled=""')
  expect(markup).toContain('<span class="ui-media-frame"></span>')
  expect(markup).not.toMatch(/样片|缩略图|role="status"/)
})
