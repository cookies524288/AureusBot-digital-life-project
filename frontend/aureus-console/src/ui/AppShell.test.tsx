import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { AppShell, ThemeSwitch } from './AppShell'
import { ShellExamples, ShellSample } from './gallery/ShellExamples'
import { WindowBar } from './WindowBar'

const ignore = () => {}

test('窗口控件只开放已有的历史方向，最大化时可还原，隐藏与退出不同', () => {
  const bar = renderToStaticMarkup(<WindowBar maximized onForward={ignore} onOpenFolder={ignore}
    onInformation={ignore} onHide={ignore} onToggleMaximized={ignore} onMinimize={ignore} />)
  expect(bar.match(/<button\b/g)).toHaveLength(7)
  const buttons = bar.match(/<button[^>]*>/g)!
  expect(buttons.find(button => button.includes('后退'))).toContain('disabled')
  expect(buttons.find(button => button.includes('前进'))).not.toContain('disabled')
  expect(bar).toContain('还原窗口')
  expect(bar).toContain('关闭到托盘')
  expect(bar).not.toContain('关闭程序')
})

test('画廊默认不挂载第二套导航，展开样例仅包含本地内容和一个已选项', () => {
  const collapsed = renderToStaticMarkup(<ShellExamples />)
  expect(collapsed).toContain('预览导航与窗口')
  expect(collapsed).not.toContain('desktop-titlebar')
  const sample = renderToStaticMarkup(<ShellSample />)
  expect(sample).toContain('窗口操作')
  expect(sample.match(/aria-current="page"/g)).toHaveLength(1)
  expect(sample.match(/<button[^>]*>/g)?.find(button => button.includes('归档'))).toContain('disabled')
  expect(sample).not.toMatch(/<main|<a\b|打开终端|退出登录/)
})

test('只渲染真实页面版心，保留抽屉插槽和主题语义', () => {
  const markup = renderToStaticMarkup(<AppShell navigation={{
    current: 'notes', home: { to: 'notes', label: '首页', name: '阅读' },
    sections: [], commands: [], onSelect: ignore,
  }} route={{ name: 'notes', destination: 'notes', resolved: 'notes', layout: { width: 'wide', bleed: true } }}
    dialogs={<ThemeSwitch dark onToggle={ignore} />}>阅读记录</AppShell>)
  expect(markup.match(/data-layout-width="wide"/g)).toHaveLength(1)
  expect(markup.match(/data-layout-bleed="true"/g)).toHaveLength(1)
  expect(markup).not.toContain('console-route-skeleton')
  expect(markup.match(/阅读记录/g)).toHaveLength(1)
  expect(markup).toContain('aria-pressed="true"')
  expect(markup).toContain('切到浅色主题')
})
