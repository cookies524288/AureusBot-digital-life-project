import { expect, test } from 'vitest'
import { speechScope } from './speech-preview'

test('指定会话和空间优先，未绑定时显示全局组，删除前提示受影响的绑定', () => {
  const groups = [{ name: '默认' }, { name: '认真', casual: false }]
  const bindings = { qzone: '认真', group: '认真' }
  expect(speechScope('private', '默认', bindings, groups)).toContain('全局 · 默认')
  for (const key of ['qzone', 'group']) {
    expect(speechScope(key, '默认', bindings, groups)).toContain('认真 · 保留原格式和尾句')
    expect(speechScope(key, '默认', bindings, groups.slice(0, 1))).toContain('已改名或删除')
  }
})
