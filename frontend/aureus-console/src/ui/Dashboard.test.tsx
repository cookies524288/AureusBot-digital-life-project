import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { DashboardPage } from './Templates'
import { DashboardCard } from './Dashboard'
import { PackedBoard } from './PackedBoard'
import { StatusEmitter } from './StatusEmitter'
import { DashboardExamples } from './gallery/DashboardExamples'
import { Terminal } from './Terminal'

test('独立面板不额外生成网格，测量容器直接包裹卡片', () => {
  const markup = renderToStaticMarkup(<DashboardPage title="整理"
    panel={<PackedBoard><DashboardCard title="计划">说明</DashboardCard></PackedBoard>} />)
  expect(markup).toMatch(/class="ui-packed-grid"><article[^>]*aria-label="计划"/)
  expect(markup).not.toContain('ui-grid')
  expect(markup.match(/<h1/g)).toHaveLength(1)
})

test('终端保留原文缩进、层级、可聚焦的读区和独立回执', () => {
  const markup = renderToStaticMarkup(<Terminal title="报告" label="原文"
    layers={['书库', '目录']} text={'行一\n  <原文>\t  '} actions="已复制" />)
  expect(markup).toContain('aria-current="location" data-tooltip="目录"')
  expect(markup).toContain('role="region" tabindex="0" aria-label="原文"')
  expect(markup).toContain('<pre>行一\n  &lt;原文&gt;\t  </pre>')
  expect(markup).toContain('已复制')
})

test('看板样例不需要真实服务或路由上下文', () => {
  const markup = renderToStaticMarkup(<DashboardExamples />)
  expect(markup).toContain('整理进度')
  expect(markup).toContain('aria-label="整理记录"')
  expect(markup).toContain('data-motion-slot="ambient-orbit"')
  expect(markup).toContain('aria-label="示例终端"')
})

test('发射器只挂载与当前状态匹配的动效，暂停时不运行', () => {
  const effects = (state: 'idle' | 'thinking' | 'paused' | 'unknown') =>
    [...renderToStaticMarkup(<StatusEmitter state={state} />).matchAll(/data-effect="([^"]+)"/g)]
      .map(([, name]) => name)
  expect(effects('idle')).toEqual(['wave', 'wave', 'wave', 'wave', 'glow'])
  expect(effects('thinking')).toEqual(['twinkle', 'twinkle', 'twinkle', 'thinking'])
  expect(effects('unknown')).toEqual(['seek', 'seek', 'seek', 'seek'])
  expect(effects('paused')).toEqual([])
})
