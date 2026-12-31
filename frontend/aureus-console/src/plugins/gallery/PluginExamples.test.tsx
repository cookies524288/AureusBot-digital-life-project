import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test, vi } from 'vitest'

import { PluginExamples, PluginExampleView } from './PluginExamples'

// Gallery controls must not connect to active packages or a real status source.
vi.mock('../PluginRuntime', () => { throw new Error('Unexpected live plugin runtime') })
vi.mock('../plugin-api', () => { throw new Error('Unexpected live plugin API') })

test('the preview lists synthetic navigation, a panel, settings and a command without deep links', () => {
  const html = renderToStaticMarkup(<PluginExamples />)
  for (const entry of ['插件预览', '本地示例', '扩展导航', '阅读清单', '阅读设置', '同步状态', '插件面板',
    '今天读完了 2 篇短文。', '设置区', '每周目标', '插件命令', '继续阅读']) {
    expect(html).toContain(entry)
  }
  expect(html).not.toMatch(/href=|autofocus|返回插件页|模拟读取结果/)
})

test.each([
  ['list', '阅读清单', '城市花园观察手册', '查看同步状态'],
  ['preferences', '阅读设置', '清单排序', '最近阅读优先'],
  ['sync', '同步状态', '增量更新', '查看插件命令'],
])('the %s preview composes a single shared page with a local return action', (route, title, field, text) => {
  const html = renderToStaticMarkup(<PluginExampleView location={{ route }} reading="unavailable"
    navigate={vi.fn()} select={vi.fn()} />)
  expect(html.match(/class="ui-template"/g)).toHaveLength(1)
  expect(html).toContain('>' + title + '</h1>')
  expect(html).toMatch(/<button[^>]*autofocus[^>]*aria-label="返回插件页"[^>]*><span data-button-face=""><svg/)
  expect(html).toContain('class="ui-facts"')
  expect(html).toContain(field)
  expect(html).toContain(text)
  expect(html).not.toContain('href=')
})

test.each([
  ['unavailable', '<dd>不可用</dd>'],
  ['disabled', '<dd>关闭</dd>'],
  ['enabled', '<dd>开启</dd>'],
  ['pending', 'class="ui-loading-dots" role="status"'],
  ['failed', 'role="alert">读取失败'],
] as const)('incremental updates expose the %s state using shared feedback', (reading, expected) => {
  const html = renderToStaticMarkup(<PluginExampleView location={{ route: 'sync' }} reading={reading}
    navigate={vi.fn()} select={vi.fn()} />)
  expect(html).toContain('>模拟读取结果</label>')
  expect(html).toContain(expected)
  expect(html.includes('aria-label="重试"')).toBe(reading === 'failed')
  const refresh = html.match(/<button[^>]*aria-label="刷新示例"[^>]*>/)?.[0]
  expect(refresh).toContain('data-circular="true"')
  expect(refresh).toContain('data-tooltip="刷新示例"')
  expect(refresh?.includes('disabled=""')).toBe(reading === 'pending')
})
