import { useLayoutEffect, useRef, type ComponentProps, type ReactElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, test, vi } from 'vitest'

import {
  ActionRow, CardHeading, Checkbox, Facts, FilterBar, FormDialog, Metrics, Outcome, SelectableRow, StageRow, Summary, Text,
  Badge, Button, Dialog, Disclosure, Drawer, EmptyState, Field, FormRow, Grid, Inline, Input, PageFrame, Progress, Select, Stack, Switch, Tabs, type TabItem,
} from './index'
import { ModalSurface } from './Dialog'
import { Icon } from './icons/Icon'
import { TabStrip, tabForKey } from './Tabs'

vi.mock('react', async importOriginal => {
  const react = await importOriginal<typeof import('react')>()
  return { ...react, useLayoutEffect: vi.fn(react.useLayoutEffect), useRef: vi.fn(react.useRef) }
})

afterEach(() => {
  vi.clearAllMocks()
  vi.unstubAllGlobals()
})

test('选择与筛选控件保持原生、可命名，行操作不嵌套在选择按钮内', () => {
  const markup = renderToStaticMarkup(<>
    <FilterBar label="查找地址" value="本机" onValueChange={vi.fn()} filters={
      <Checkbox label="停用" checked disabled name="disabled" onCheckedChange={vi.fn()} />
    } />
    <SelectableRow label="本机" selected description="内网" onSelect={vi.fn()}
      actions={<Button>打开</Button>} />
  </>)
  expect(markup).toContain('role="search" aria-label="查找地址"')
  expect(markup).toMatch(/<input[^>]+aria-label="查找地址"[^>]+type="search"[^>]+value="本机"/)
  expect(markup).toMatch(/type="checkbox"[^>]+disabled=""[^>]+checked=""/)
  expect(markup).toMatch(/aria-pressed="true" aria-label="本机" aria-describedby="([^"]+)"[^>]*><span data-button-face=""><span>本机<\/span><span id="\1">内网<\/span><\/span><\/button><button[^>]*><span data-button-face="">打开/)
})

test('事实保留顺序、零值与布尔值，空内容不占位，摘要仅在有明细时可展开', () => {
  const items = [
    { label: '队列', value: 0 }, { label: '增量', value: false }, { label: '自动', value: true },
    { label: '缺失', value: null }, { label: '空白', value: '' }, { label: '缺省', value: undefined },
  ]
  const markup = renderToStaticMarkup(<>
    <CardHeading title="任务" id="jobs" />
    <Summary text="已结束" detail={<Facts items={items} />} />
    <Summary text="没有变更" />
    <Text role="status">已读取</Text>
  </>)
  expect(markup).toContain('<h3 id="jobs">任务</h3></header>')
  expect(markup).toContain('<dt>队列</dt><dd>0</dd>')
  expect(markup).toContain('<dt>增量</dt><dd>否</dd>')
  expect(markup).toContain('<dt>自动</dt><dd>是</dd>')
  expect(markup).not.toMatch(/缺失|空白|缺省/)
  expect(markup.match(/<summary/g)).toHaveLength(1)
  expect(markup).toContain('role="status">已读取')
  expect(renderToStaticMarkup(<Facts items={items.slice(3)} />)).toBe('')
  expect(renderToStaticMarkup(<ActionRow label="任务操作" actions={[]} />)).toBe('')
})

test('指标按值配对，缺失的项和无数据的说明入口均不展示', () => {
  const missing = { label: '总计', value: undefined }
  expect(renderToStaticMarkup(<Metrics label="本次" help="单位为秒" items={[missing]} />)).toBe('')
  const html = renderToStaticMarkup(<Metrics label="本次" help="单位为秒"
    items={[missing, { label: '排队', value: 0 }, { label: '传输', value: 0.4 }]} />)
  expect(html).toMatch(/aria-describedby="([^"]+)".*本次<\/button><div id="\1".*单位为秒/)
  expect(html).toContain('<dl><div><dt>排队</dt><dd>0</dd></div><div><dt>传输</dt><dd>0.4</dd></div></dl>')
  expect(html).not.toContain('总计')
})

test('阶段的状态和用时独立展示，只有依据或原因可以展开，原文保留缩进和换行', () => {
  const html = renderToStaticMarkup(<>
    <Outcome title="正在重试" context="第 2 次" tone="running" />
    <StageRow label="首次发送" status="失败" duration="0 秒" reason="超时" tone="error">
      <Text preserve>{'第一行\n  甲 · 乙<原文>'}</Text>
    </StageRow>
    <StageRow label="传输" status="等待中" tone="running">{[false, null, []]}</StageRow>
    <StageRow label="重试" status="已取消" tone="cancelled" reason="切换会话" />
  </>)
  expect(html).toMatch(/正在重试<\/strong><span[^>]*>第 2 次<\/span>/)
  expect(html.match(/<summary/g)).toHaveLength(2)
  expect(html).toMatch(/首次发送<\/span><span[^>]*>失败<\/span><span[^>]*>0 秒<\/span><span[^>]*>超时<\/span><\/summary>/)
  expect(html).toContain('data-preserve="true">第一行\n  甲 · 乙&lt;原文&gt;</p>')
  expect(html).toMatch(/<div class="ui-stage-row" data-tone="running">.*等待中.*ui-anim-activity-blink" aria-hidden="true"/)
  expect(html).toMatch(/已取消<\/span><span[^>]*>切换会话<\/span><\/summary>/)
})

test('忙碌时禁用整组操作和表单关闭、提交，选项保留原生标签与值', () => {
  const markup = renderToStaticMarkup(<FormDialog open busy title="编辑" submitLabel="保存" onClose={vi.fn()}
    onSubmit={vi.fn()} error="提交失败">
    <Select options={[{ label: '内网', value: 'local' }, { label: '远程', value: 'remote', disabled: true }]} />
    <ActionRow label="工具" busy actions={[{ icon: 'link', label: '连接', onClick: vi.fn() }, { icon: 'logout', label: '退出', onClick: vi.fn() }]} />
  </FormDialog>)
  expect(markup).toContain('closedby="none"')
  expect(markup).toContain('<fieldset disabled="">')
  expect(markup.match(/<button[^>]+disabled=""/g)).toHaveLength(3)
  expect(markup).toMatch(/<button(?=[^>]+type="submit")(?=[^>]+aria-disabled="true")[^>]+aria-busy="true"/)
  expect(markup).toMatch(/<form id="([^"]+)".*<button(?=[^>]+type="submit")[^>]+form="\1"/)
  expect(markup).toContain('role="alert">提交失败')
  expect(markup).toContain('<option value="local">内网</option>')
  expect(markup).toContain('<option value="remote" disabled="">远程</option>')
  expect(renderToStaticMarkup(<FormDialog open={false} busy={false} title="编辑" submitLabel="保存"
    onClose={vi.fn()} onSubmit={vi.fn()}>未打开</FormDialog>)).toBe('')
})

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

test('按钮区分单个字形、纯图标、图文组合和整宽入口', () => {
  for (const child of ['开', ' ↩️ ', 0, <Icon name="refresh" />]) {
    expect(renderToStaticMarkup(<Button>{child}</Button>)).toContain('data-square="true"')
  }
  expect(renderToStaticMarkup(<Button>高级</Button>)).not.toContain('data-square')
  expect(renderToStaticMarkup(<Button><Icon name="refresh" />刷新</Button>)).not.toContain('data-square')
  expect(renderToStaticMarkup(<Button fullWidth>开</Button>)).not.toContain('data-square')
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

test.each([Field, FormRow])('只有需要校验的字段预留错误行，在错误消失时解除关联', Component => {
  for (const error of [undefined, false, '输入有误']) {
    const markup = renderToStaticMarkup(<Component label="名称" error={error}><Input id="name" /></Component>)
    expect(markup).toContain('class="ui-field-error"')
    expect(markup.includes('role="alert"')).toBe(Boolean(error))
    expect(markup.includes('aria-describedby="name-error"')).toBe(Boolean(error))
    expect(markup.includes('aria-invalid="true"')).toBe(Boolean(error))
  }
  expect(renderToStaticMarkup(<Component label="名称"><Input /></Component>)).not.toContain('ui-field-error')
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
    const viewport = new EventTarget()
    const style = { removeProperty: vi.fn(), setProperty: vi.fn() }
    const dialog = { open: false, style, showModal: vi.fn(() => { dialog.open = true }), close: vi.fn() }
    let height = '341.5px'
    vi.stubGlobal('window', viewport)
    vi.stubGlobal('getComputedStyle', () => ({ height }))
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
    const cleanups = vi.mocked(useLayoutEffect).mock.calls.map(([effect]) => effect())
    expect(dialog.showModal).toHaveBeenCalledOnce()
    if (surface === 'dialog') {
      expect(style.setProperty).toHaveBeenCalledExactlyOnceWith('--dialog-open-height', height)
      height = '212px'
      viewport.dispatchEvent(new Event('resize'))
      expect(style.setProperty).toHaveBeenLastCalledWith('--dialog-open-height', height)
    } else expect(style.setProperty).not.toHaveBeenCalled()

    function Cancel() {
      const element = ModalSurface({ surface, open: true, title: '示例', onOpenChange }) as ReactElement<ComponentProps<'dialog'>>
      const event = { defaultPrevented: false, preventDefault: vi.fn() }
      element.props.onCancel?.(event as unknown as Parameters<NonNullable<ComponentProps<'dialog'>['onCancel']>>[0])
      expect(event.preventDefault).toHaveBeenCalledOnce()
      return element
    }

    renderToStaticMarkup(<Cancel />)
    expect(onOpenChange).toHaveBeenCalledExactlyOnceWith(false)
    for (const cleanup of cleanups) cleanup?.()
    viewport.dispatchEvent(new Event('resize'))
    expect(style.setProperty).toHaveBeenCalledTimes(surface === 'dialog' ? 2 : 0)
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
    const strip = element.props.children[0] as ReactElement<ComponentProps<typeof TabStrip>>
    const tabList = TabStrip(strip.props) as ReactElement<{ children: [ReactElement<{ className?: string }>, Tab[]] }>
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

test.each([undefined, true, false])('Disclosure keeps native toggling with open=%s', open => {
  const onToggle = vi.fn()
  const element = Disclosure({ summary: '详情', open, onToggle, children: '内容' })
  expect(element.props.open).toBe(open)
  expect(element.props.onToggle).toBe(onToggle)
  expect(element.props.children[0].props.onClick).toBeUndefined()
})
