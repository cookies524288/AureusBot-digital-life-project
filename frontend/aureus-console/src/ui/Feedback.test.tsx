import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test, vi } from 'vitest'

import { DataTable } from './DataTable'
import { CollectionFeedback, CollectionNotice } from './Collection'
import { LoadingDots, ReceiptAction, RegionFeedback } from './index'
import { ICON_PATHS } from './icons/registry'

test('回执各阶段固定方形按钮、保留提示，挂起时不撤走焦点', () => {
  for (const [phase, current] of [
    ['idle', '保存'], ['pending', '保存中'], ['error', '重试'], ['success', '已保存'],
  ] as const) {
    const markup = renderToStaticMarkup(<ReceiptAction phase={phase} operation="保存名称" label="保存"
      pendingLabel="保存中" successLabel="已保存" errorLabel="重试" />)
    expect(markup).toContain('aria-label="保存名称"')
    expect(markup).toContain(`data-tooltip="${current}"`)
    expect(markup).toContain('data-square="true"')
    expect(markup).toContain(phase === 'success' ? ICON_PATHS.check : ICON_PATHS.save)
    expect(markup).not.toContain('data-reserved')
    expect(markup).not.toContain(' disabled=""')
    expect(markup.includes('aria-disabled="true"')).toBe(phase === 'pending')
  }
})

test('稳定区域仅播报短消息，保留可独立展开的详情与重试', () => {
  const html = renderToStaticMarkup(<RegionFeedback compact phase="stale" operation="运行状态"
    message="未更新" detail="请求超时" action={{ label: '重试', ariaLabel: '重试运行状态', onClick: vi.fn() }} />)
  expect(html.match(/role="(?:status|alert)"/g)).toEqual(['role="status"'])
  expect(html).toContain('aria-atomic="true">未更新</span>')
  expect(html).toMatch(/popoverTarget="([^"]+)".*id="\1".*popover="auto"[^>]*>请求超时/i)
  expect(html).toContain('aria-label="重试运行状态"')
  expect(html).toContain('data-circular="true"')
  expect(html).not.toContain('<dialog')
})

test('集合反馈没有文字占位行，加载点和错误重试仍在原区域', () => {
  const operation = '读取合成列表'
  for (const phase of ['idle', 'pending', 'error', 'success', 'stale', 'uncertain'] as const) {
    expect(renderToStaticMarkup(<CollectionFeedback read={{ operation, phase }}
      change={{ operation: '合成操作', phase, message: '结果通知' }} />)).toBe('')
  }
  const dots = renderToStaticMarkup(<CollectionNotice operation={operation} phase="pending"
    message={<LoadingDots inline label="正在读取合成列表…" />} />)
  expect(dots).toContain('正在读取合成列表…')
  const retry = renderToStaticMarkup(<CollectionFeedback read={{ operation, phase: 'error', message: '读取失败',
    action: { label: '重试', onClick: vi.fn() } }} />)
  expect(retry).toContain('aria-label="重试"')
  expect(retry).toContain('data-circular="true"')
  expect(retry).not.toContain('读取失败')
})

test('刷新保留读屏名称、圆形和焦点，等待期间禁止重复提交', () => {
  for (const pending of [false, true]) {
    const html = renderToStaticMarkup(<RegionFeedback phase={pending ? 'pending' : 'idle'} operation="密钥列表状态"
      action={{ label: '刷新列表', icon: 'refresh', pending, onClick: vi.fn() }} />)
    expect(html).toContain('data-circular="true"')
    expect(html).toContain('aria-label="刷新列表"')
    expect(html).toContain('data-tooltip="刷新列表"')
    expect(html.includes('aria-disabled="true"')).toBe(pending)
    expect(html).not.toContain(' disabled=""')
  }
})

test('需立即纠正的表单错误在同一位置播报', () => {
  for (const message of ['', '名称已存在']) {
    const html = renderToStaticMarkup(<RegionFeedback operation="校验名称" announcement="alert"
      message={message} phase={message ? 'error' : 'idle'} />)
    expect(html.match(/role="(?:status|alert)"/g)).toEqual(['role="alert"'])
    expect(html).toContain(`aria-atomic="true">${message}</span>`)
  }
})

test('局部加载点保留一个可读状态，隐藏动画的视觉内容', () => {
  const markup = renderToStaticMarkup(<RegionFeedback operation="状态" phase="pending"
    message={<LoadingDots inline label="正在读取列表…" />} />)
  expect(markup.match(/role="status"/g)).toHaveLength(1)
  expect(markup).toContain('data-inline="true"')
  expect(markup).toContain('<span class="ui-sr-only">正在读取列表…</span><span aria-hidden="true"></span>')
})

test('读取按钮固定尺寸，等待时使用内联加载点', () => {
  for (const phase of ['idle', 'pending'] as const) {
    const markup = renderToStaticMarkup(<ReceiptAction icon="history" operation="查询" label="读取更多" phase={phase}
      loadingLabel="正在读取…" />)
    expect(markup).toContain('data-square="true"')
    expect(markup).toContain(phase === 'pending' ? 'role="status"' : ICON_PATHS.history)
    expect(markup.includes('class="ui-loading-dots"')).toBe(phase === 'pending')
  }
})

test('表格首次读取保留表头，显示内容后移除占位行', () => {
  function render(rows: string[]) {
    return renderToStaticMarkup(<DataTable label="项目" rows={rows} rowKey={row => row}
      columns={[{ label: '名称', cell: row => row }, { label: '状态', cell: () => '可用' }]}
      empty={<LoadingDots label="正在读取表格…" />} />)
  }
  expect(render([])).toMatch(/<thead>.*名称.*状态.*<td colSpan="2">.*ui-loading-dots/i)
  expect(render(['示例'])).not.toContain('ui-loading-dots')
})
