import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test, vi } from 'vitest'

import { ConfirmDialog } from './ConfirmDialog'

test('ConfirmDialog 渲染原生 dialog、标题、正文与操作按钮', () => {
  const markup = renderToStaticMarkup(
    <ConfirmDialog
      open
      title="关闭程序"
      message="确定要关闭 Aureus 吗？"
      confirmLabel="确定关机"
      cancelLabel="再想想"
      danger
      onConfirm={vi.fn()}
      onCancel={vi.fn()}
    />,
  )
  expect(markup).toContain('<dialog')
  expect(markup).toContain('class="ui-dialog ui-confirm-dialog"')
  expect(markup).toContain('关闭程序')
  expect(markup).toContain('确定要关闭 Aureus 吗？')
  expect(markup).toContain('ui-btn-danger')
  expect(markup).toContain('确定关机')
  expect(markup).toContain('再想想')
})

test('ConfirmDialog 在 pending 时禁用两个按钮', () => {
  const markup = renderToStaticMarkup(
    <ConfirmDialog open title="删除" pending onConfirm={vi.fn()} onCancel={vi.fn()} />,
  )
  expect(markup.match(/disabled=""/g)).toHaveLength(2)
})
