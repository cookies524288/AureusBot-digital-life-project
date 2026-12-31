import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test, vi } from 'vitest'

import { DecisionButton } from './Button'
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
  expect(markup).toContain('data-tooltip="确定关机"')
  expect(markup).toContain('data-tooltip="再想想"')
  expect(markup).toMatch(/aria-label="再想想"[^>]*><span data-button-face="">取消<\/span><\/button>.*aria-label="确定关机"[^>]*><span data-button-face="">确认<\/span><\/button>/)
})

test('ConfirmDialog 在 pending 时禁用两个按钮', () => {
  const markup = renderToStaticMarkup(
    <ConfirmDialog open title="删除" pending onConfirm={vi.fn()} onCancel={vi.fn()} />,
  )
  expect(markup.match(/disabled=""/g)).toHaveLength(2)
  expect(markup).toMatch(/data-decision="cancel"[^>]*><span data-button-face="">取消<\/span><\/button>.*data-decision="confirm"[^>]*><span data-button-face="">确认<\/span><\/button>/)
})

test('确认操作保留表单、焦点、描述和提示，附加信息不改变可见内容', () => {
  const markup = renderToStaticMarkup(<DecisionButton choice="confirm" label="确认导入" title="导入已选条目"
    type="submit" form="example" autoFocus aria-describedby="cost" />)
  expect(markup).toContain('form="example"')
  expect(markup).toContain('autofocus=""')
  expect(markup).toContain('aria-describedby="cost"')
  expect(markup).toContain('data-tooltip="导入已选条目"')
  expect(markup).toContain('aria-label="确认导入"')
  expect(markup).toMatch(/type="submit"[^>]*><span data-button-face="">确认<\/span><\/button>/)
})
