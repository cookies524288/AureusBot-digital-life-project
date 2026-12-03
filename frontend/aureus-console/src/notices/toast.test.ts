import { beforeEach, expect, test } from 'vitest'

import { clearToasts, dismissNotices, getToasts, markToastLeaving, pushToast, subscribeToasts } from './toast'

beforeEach(() => clearToasts())

test('相同提示不重复入队，空消息忽略', () => {
  pushToast('连不上服务', 'error')
  pushToast('连不上服务', 'error')
  pushToast('')
  expect(getToasts()).toHaveLength(1)
})

test('按类别关闭只让连接提示退场，别的错误不受影响', () => {
  pushToast('连接中断，正在重连…', '', 'connection')
  pushToast('保存失败', 'error')
  dismissNotices('connection')
  // 与旧壳一致：先标记 leaving 播放退场动画，动画结束后才移除。
  expect(getToasts().map(item => [item.message, item.leaving])).toEqual([
    ['连接中断，正在重连…', true],
    ['保存失败', false],
  ])
})

test('正在退场的提示不阻塞同一提示再次出现', () => {
  pushToast('已保存', 'ok')
  markToastLeaving(getToasts()[0].id)
  pushToast('已保存', 'ok')
  expect(getToasts()).toHaveLength(2)
  expect(getToasts()[0].leaving).toBe(true)
  expect(getToasts()[1].leaving).toBe(false)
})

test('订阅者在入队和按类别关闭时收到通知', () => {
  let calls = 0
  const stop = subscribeToasts(() => { calls += 1 })
  pushToast('已保存', 'ok')
  pushToast('连接中断', '', 'connection')
  dismissNotices('connection')
  expect(calls).toBe(3)
  stop()
})
