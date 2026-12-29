import { renderToStaticMarkup } from 'react-dom/server'
import { beforeEach, expect, test } from 'vitest'

import { noticeSlots, ScopedNotices, ToastHost } from './ToastHost'
import { clearToasts, pushToast } from './toast'

beforeEach(() => clearToasts())

test('页面通知缺少宿主时明确失败，不得插回正文', () => {
  const notices = <ScopedNotices label="结果" cards={[{ id: 1, message: '合成回执', onDismiss() {} }]} />
  expect(() => renderToStaticMarkup(notices)).toThrow('ToastHost')
  expect(renderToStaticMarkup(<ToastHost>{notices}</ToastHost>)).not.toContain('合成回执')
})

test('全局 toast host 渲染旧 notice-card，并带连接类别', () => {
  pushToast('连接中断，正在重连…', 'error', 'connection')
  const markup = renderToStaticMarkup(<ToastHost />)
  expect(markup).toContain('class="toast-host"')
  expect(markup).toContain('class="notice-card error"')
  expect(markup).toContain('data-notice-category="connection"')
  expect(markup).toContain('连接中断，正在重连…')
  expect(markup).not.toContain('aria-live=')
})

test('四条只挂载前三条，重复计数不会增加实时区域', () => {
  for (const operation of ['一', '二', '三', '四', '二']) pushToast(operation, 'error', 'shell', operation)
  const markup = renderToStaticMarkup(<ToastHost />)
  expect(markup.match(/role="alert"/g)).toHaveLength(3)
  expect(markup).toContain('aria-hidden="true" class="notice-count">×2')
  expect(markup).not.toContain('四')
})

test('通知和报错独立计数，各自最多三张，只有已满的一角淘汰最早项', () => {
  for (const key of ['甲', '乙', '丙']) {
    pushToast('通知' + key, 'ok')
    pushToast('错误' + key, 'error')
  }
  pushToast('错误丁', 'error')
  const [top, bottom] = renderToStaticMarkup(<ToastHost />).split('data-corner="bottom"')
  expect(top.match(/class="notice-card ok"/g)).toHaveLength(3)
  expect(top).not.toContain('错误')
  expect(bottom.match(/role="alert"/g)).toHaveLength(3)
  expect(bottom).toContain('class="notice-card error leaving"')
  expect(bottom).not.toContain('错误丁')
})

test('跨来源按到达时间排序，退场中的旧项不会因后续关闭而重新出现', () => {
  const entries = (...keys: string[]) => keys.map(key => ({ key, leaving: false }))
  const first = noticeSlots([], entries('等待', '测速', '全局'))
  const full = noticeSlots(first, entries('全局', '新全局', '测速', '等待'))
  expect(full).toEqual([{ key: '等待', leaving: true }, ...entries('测速', '全局', '新全局')])
  const reduced = noticeSlots(full, entries('全局', '测速', '等待'))
  expect(reduced[0]).toEqual({ key: '等待', leaving: true })
  const burst = noticeSlots(reduced, entries('全局', '测速', '等待', '一', '二', '三', '四'))
  expect(burst.filter(slot => !slot.leaving)).toEqual(entries('二', '三', '四'))
})
