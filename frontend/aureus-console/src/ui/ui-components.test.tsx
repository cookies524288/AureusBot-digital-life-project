import { useLayoutEffect, useRef, type ComponentProps, type ReactElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, test, vi } from 'vitest'

import {
  Badge, Button, Dialog, Disclosure, Drawer, EmptyState, Field, FormRow, Grid, Inline, Input, PageFrame, Progress, Select, Stack, Switch, Tabs, type TabItem,
} from './index'
import { ModalSurface } from './Dialog'
import { tabForKey } from './Tabs'

vi.mock('react', async importOriginal => {
  const react = await importOriginal<typeof import('react')>()
  return { ...react, useLayoutEffect: vi.fn(react.useLayoutEffect), useRef: vi.fn(react.useRef) }
})

afterEach(() => vi.clearAllMocks())

test('PageFrame、Stack 与 Inline 输出布局属性，并透传原生 DOM 属性', () => {
  const markup = renderToStaticMarkup(
    <PageFrame width="wide" bleed id="summary" className="preview">
      <Stack gap="section" align="end" role="group">
        <Inline gap="xs" align="baseline" justify="between" wrap={false}>摘要</Inline>
      </Stack>
    </PageFrame>,
  )
  expect(markup).toContain('id="summary" class="ui-page-frame preview" data-layout-width="wide" data-layout-bleed="true"')
  expect(markup).toContain('role="group" class="ui-stack" data-gap="section" data-align="end"')
  expect(markup).toContain('class="ui-inline" data-gap="xs" data-align="baseline" data-justify="between"')
  expect(markup).not.toContain('data-wrap')
  expect(renderToStaticMarkup(<Inline>工具栏</Inline>)).toContain('data-wrap=""')
})

test('Grid 支持固定列和自适应最小宽度', () => {
  const fixed = renderToStaticMarkup(<Grid columns={3} gap="lg" className="tiles">条目</Grid>)
  expect(fixed).toContain('class="ui-grid tiles" data-gap="lg" data-columns="3"')
  const adaptive = renderToStaticMarkup(<Grid minItemWidth="12em" aria-label="条目网格">条目</Grid>)
  expect(adaptive).toContain('aria-label="条目网格" class="ui-grid" data-gap="md"')
  expect(adaptive).toContain('--ui-grid-item-width:12em')
  expect(adaptive).not.toContain('data-columns')
})

test('FormRow 对齐现有控件并为读屏器关联标签、说明与错误', () => {
  const markup = renderToStaticMarkup(
    <FormRow label="标题" htmlFor="heading" description="填写会话标题" error="请输入标题。" className="summary-field">
      <Input aria-describedby="existing" />
    </FormRow>,
  )
  expect(markup).toContain('class="ui-form-row summary-field"')
  expect(markup).toContain('for="heading">标题</label>')
  expect(markup).toContain('id="heading"')
  expect(markup).toContain('aria-describedby="existing heading-description heading-error"')
  expect(markup).toContain('aria-invalid="true"')
  expect(markup).toContain('id="heading-description">填写会话标题')
  expect(markup).toContain('id="heading-error">请输入标题。')
})

test.each(['default', 'primary', 'danger', 'ghost'] as const)('Button 渲染 %s 语义样式', variant => {
  const markup = renderToStaticMarkup(<Button variant={variant}>保存</Button>)
  const classes = variant === 'default' ? 'ui-btn' : `ui-btn ui-btn-${variant}`
  expect(markup).toContain(`class="${classes}"`)
  expect(markup).toContain('type="button"')
})

test('Button 加载时暴露忙碌状态并禁用，保留名称与原生属性', () => {
  const markup = renderToStaticMarkup(
    <Button size="sm" className="aligned" iconOnly loading aria-label="保存" name="save" type="submit">保存</Button>,
  )
  expect(markup).toContain('class="ui-btn ui-btn-sm ui-btn-icon aligned"')
  expect(markup).toContain('aria-busy="true"')
  expect(markup).toContain('aria-label="保存"')
  expect(markup).toContain('disabled=""')
  expect(markup).toContain('name="save"')
  expect(markup).toContain('type="submit"')
})

test('Select 保持原生表单值，且只有一层共用箭头容器', () => {
  const markup = renderToStaticMarkup(
    <Select size="sm" className="aligned" name="theme" aria-label="主题" defaultValue="dark" disabled>
      <option value="light">浅色</option><option value="dark">深色</option>
    </Select>,
  )
  expect(markup.match(/ui-select-wrap/g)).toHaveLength(1)
  expect(markup).toContain('class="ui-select-wrap aligned"')
  expect(markup).toContain('class="ui-select ui-select-sm"')
  expect(markup).toContain('<option value="dark" selected="">')
  expect(markup).toContain('name="theme"')
  expect(markup).toContain('disabled=""')
  expect(markup).not.toContain('size=')
})

test('Field 关联标签、帮助和错误，同时保留调用方已有的描述', () => {
  const markup = renderToStaticMarkup(
    <Field label="地址" description="填写网页链接" error="需要以 https 开头">
      <Input id="address" aria-describedby="additional" required />
    </Field>,
  )
  expect(markup).toContain('for="address"')
  expect(markup).toContain('id="address"')
  expect(markup).toContain('aria-describedby="additional address-description address-error"')
  expect(markup).toContain('aria-invalid="true"')
  expect(markup).toContain('id="address-description">填写网页链接')
  expect(markup).toContain('id="address-error">需要以 https 开头')
  expect(markup).toContain('required=""')

  const valid = renderToStaticMarkup(<Field label="地址"><Input /></Field>)
  expect(valid).toMatch(/for="([^"]+)"[^>]*>地址<\/label><input id="\1"/)
  expect(valid).not.toContain('aria-invalid')
})

test('Switch 用原生复选框提供表单状态和键盘操作', () => {
  const markup = renderToStaticMarkup(<Switch name="daily" defaultChecked disabled aria-label="每天运行" />)
  expect(markup).toContain('class="ui-switch"')
  expect(markup).toContain('type="checkbox" role="switch"')
  expect(markup).toContain('checked=""')
  expect(markup).toContain('disabled=""')
  expect(markup).toContain('aria-label="每天运行"')
  expect(markup).toContain('class="ui-switch-track" aria-hidden="true"')
})

test.each([['dialog', Dialog], ['drawer', Drawer]] as const)(
  '%s 通过 showModal 打开，原生 Escape 取消事件请求关闭且执行 close',
  (surface, Component) => {
    const dialog = { showModal: vi.fn(), close: vi.fn() }
    vi.mocked(useRef).mockReturnValueOnce({ current: dialog })
    const onOpenChange = vi.fn()
    const markup = renderToStaticMarkup(
      <Component open title="示例" actions={<Button>完成</Button>} onOpenChange={onOpenChange}>正文</Component>,
    )
    expect(markup).toContain(`class="ui-${surface}"`)
    expect(markup).toContain('ui-dialog-head')
    expect(markup).toContain('ui-dialog-body')
    expect(markup).toContain('ui-dialog-actions')
    expect(markup).toContain('closedby="any"')
    // Vitest 使用 Node 环境。模拟 React 提交效果并检查实际绑定的原生取消处理器。
    const effect = vi.mocked(useLayoutEffect).mock.calls[0][0]
    const cleanup = effect()
    expect(dialog.showModal).toHaveBeenCalledOnce()

    function Cancel() {
      const element = ModalSurface({ surface, open: true, title: '示例', onOpenChange }) as ReactElement<ComponentProps<'dialog'>>
      const event = { defaultPrevented: false, preventDefault: vi.fn() }
      element.props.onCancel?.(event as unknown as Parameters<NonNullable<ComponentProps<'dialog'>['onCancel']>>[0])
      expect(event.preventDefault).toHaveBeenCalledOnce()
      return element
    }

    renderToStaticMarkup(<Cancel />)
    expect(onOpenChange).toHaveBeenCalledExactlyOnceWith(false)
    cleanup?.()
    expect(dialog.close).toHaveBeenCalledOnce()
  },
)

const items: readonly TabItem[] = [
  { id: 'first', label: '第一项', content: '内容一' },
  { id: 'disabled', label: '关闭项', content: '不可用', disabled: true },
  { id: 'last', label: '第三项', content: '内容三' },
]

test('Tabs 渲染关联面板，唯一的当前项可以通过 Tab 键访问', () => {
  const markup = renderToStaticMarkup(<Tabs items={items} value="last" aria-label="分组" />)
  expect(markup).toContain('role="tablist" aria-label="分组"')
  expect(markup).toMatch(/<button[^>]+id="([^"]+)"[^>]+aria-selected="true" aria-controls="([^"]+)" tabindex="0"[^>]*>第三项/)
  const selected = markup.match(/<button[^>]+id="([^"]+)"[^>]+aria-selected="true" aria-controls="([^"]+)"/)!
  expect(markup).toContain(`id="${selected[2]}" role="tabpanel" aria-labelledby="${selected[1]}" tabindex="0"`)
  expect(markup.match(/role="tabpanel"[^>]*hidden=""/g)).toHaveLength(2)
})

test('Tabs 支持方向键和首尾键，轮转时跳过禁用项', () => {
  expect(tabForKey(items, 'first', 'ArrowRight', false)).toBe('last')
  expect(tabForKey(items, 'last', 'ArrowRight', false)).toBe('first')
  expect(tabForKey(items, 'last', 'ArrowLeft', false)).toBe('first')
  expect(tabForKey(items, 'first', 'ArrowLeft', true)).toBe('last')
  expect(tabForKey(items, 'last', 'Home', false)).toBe('first')
  expect(tabForKey(items, 'first', 'End', false)).toBe('last')
  expect(tabForKey(items, 'first', 'Tab', false)).toBeUndefined()
})

test('按下下一项方向键时 Tabs 转移焦点，并请求切换关联面板', () => {
  const onValueChange = vi.fn()
  const focus = vi.fn()
  const getElementById = vi.fn(() => ({ focus }))
  const preventDefault = vi.fn()
  vi.stubGlobal('getComputedStyle', () => ({ direction: 'ltr' }))

  function KeyDown() {
    type Tab = ReactElement<ComponentProps<'button'>>
    const element = Tabs({ items, value: 'first', onValueChange })
    const tabList = element.props.children[0] as ReactElement<{ children: [ReactElement<{ className?: string }>, Tab[]] }>
    const [indicator, buttons] = tabList.props.children
    expect(indicator.props.className).toBe('ui-tab-indicator')
    const [first, , last] = buttons
    const event = { key: 'ArrowRight', currentTarget: { ownerDocument: { getElementById } }, preventDefault }
    first.props.onKeyDown?.(event as unknown as Parameters<NonNullable<ComponentProps<'button'>['onKeyDown']>>[0])
    expect(getElementById).toHaveBeenCalledExactlyOnceWith(last.props.id)
    return element
  }

  try {
    renderToStaticMarkup(<KeyDown />)
    expect(preventDefault).toHaveBeenCalledOnce()
    expect(focus).toHaveBeenCalledOnce()
    expect(onValueChange).toHaveBeenCalledExactlyOnceWith('last')
  } finally {
    vi.unstubAllGlobals()
  }
})

test('compact loading messages retain status semantics without changing full empty states', () => {
  const loading = renderToStaticMarkup(<EmptyState compact role="status" title="正在读取时间线…" />)
  expect(loading).toContain('data-compact="true"')
  expect(loading).toContain('role="status"')
  expect(loading).toContain('正在读取时间线…')
  const full = renderToStaticMarkup(<EmptyState title="暂无内容" description="请稍后查看" />)
  expect(full).not.toContain('data-compact')
  expect(full).not.toContain('role="status"')
  expect(full).toContain('请稍后查看')
})

test('Badge、Progress 与 Disclosure 保留文本、原生进度和展开语义', () => {
  expect(renderToStaticMarkup(<Badge tone="ok">已连接</Badge>)).toContain('data-tone="ok">已连接')
  expect(renderToStaticMarkup(<Progress aria-label="载入" value={3} max={4} />)).toContain('value="3" max="4"')
  expect(renderToStaticMarkup(<Progress aria-label="载入" />)).not.toContain('value=')
  expect(renderToStaticMarkup(<Disclosure open summary="详情">内容</Disclosure>))
    .toContain('<details open="" class="ui-disclosure"><summary class="ui-disclosure-summary">详情</summary><div class="ui-disclosure-content">内容</div></details>')
})

test('Disclosure 在非受控切换时通过 WAAPI 平滑展开与收起', () => {
  const animation = { cancel: vi.fn(), onfinish: null as (() => void) | null, oncancel: null as (() => void) | null }
  const content = { scrollHeight: 120, animate: vi.fn(() => animation) }
  const details = { open: false }
  vi.mocked(useRef).mockReturnValueOnce({ current: details }).mockReturnValueOnce({ current: content }).mockReturnValueOnce({ current: null })
  vi.stubGlobal('matchMedia', () => ({ matches: false }))
  vi.stubGlobal('getComputedStyle', () => ({ getPropertyValue: () => '200ms' }))

  try {
    const element = Disclosure({ summary: '详情', children: '内容' }) as ReactElement<{ children: [ReactElement<ComponentProps<'summary'>>, ReactElement] }>
    const summaryEl = element.props.children[0]
    const preventDefault = vi.fn()
    summaryEl.props.onClick?.({ preventDefault } as unknown as Parameters<NonNullable<ComponentProps<'summary'>['onClick']>>[0])
    expect(preventDefault).toHaveBeenCalledOnce()
    expect(details.open).toBe(true)
    expect(content.animate).toHaveBeenCalledOnce()
    animation.onfinish?.()

    summaryEl.props.onClick?.({ preventDefault } as unknown as Parameters<NonNullable<ComponentProps<'summary'>['onClick']>>[0])
    expect(content.animate).toHaveBeenCalledTimes(2)
    animation.onfinish?.()
    expect(details.open).toBe(false)
  } finally {
    vi.unstubAllGlobals()
  }
})
