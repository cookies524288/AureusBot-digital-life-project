import { renderToStaticMarkup } from 'react-dom/server'
import { beforeEach, expect, test } from 'vitest'

import { ToastHost } from './ToastHost'
import { clearToasts, pushToast } from './toast'

beforeEach(() => clearToasts())

test('全局 toast host 渲染旧 notice-card，并带连接类别', () => {
  pushToast('连接中断，正在重连…', 'error', 'connection')
  const markup = renderToStaticMarkup(<ToastHost />)
  expect(markup).toContain('class="toast-host"')
  expect(markup).toContain('class="notice-card error"')
  expect(markup).toContain('data-notice-category="connection"')
  expect(markup).toContain('连接中断，正在重连…')
})
