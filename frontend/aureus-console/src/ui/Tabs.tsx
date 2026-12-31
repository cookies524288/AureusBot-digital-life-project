import { createContext, useContext, useId, useLayoutEffect, useRef, useState, type ComponentPropsWithRef, type CSSProperties, type ReactNode } from 'react'

import { uiClassName } from './class-name'
import { Inline } from './Inline'
import { Destination } from './NavItem'
import { ScrollEdge } from './ScrollEdge'
import { revealPanel } from './motion/updates'
import { useReadingPosition } from './reading'

const PanelContext = createContext<{ current: boolean } | null>(null)

/** A persistent workbench hosts independently mounted route panels. */
export function PanelOutlet({ children }: { children: ReactNode }) {
  const mounted = useRef(false)
  useLayoutEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])
  return <PanelContext.Provider value={mounted}>{children}</PanelContext.Provider>
}

type PanelIdentity = { id: string; labelledBy: string; scrollable?: false; title?: never }
  | { id?: never; labelledBy?: never; scrollable: true; title?: string }

export function RoutePanel({ id, labelledBy, scrollable, title, children }: PanelIdentity & { children: ReactNode }) {
  const parent = useContext(PanelContext)
  const panel = useRef<HTMLDivElement>(null)
  useReadingPosition(panel, scrollable && title ? 'panel:' + title : undefined)
  useLayoutEffect(() => {
    if (parent?.current && panel.current) return revealPanel(panel.current)
  }, [parent])
  return <div ref={panel} id={id} className="ui-tab-panel" data-scrollable={scrollable || undefined}
    role={scrollable ? undefined : 'tabpanel'} aria-labelledby={labelledBy}>
    {title && <h2 className="ui-sr-only">{title}</h2>}
    <PanelContext.Provider value={null}>{children}</PanelContext.Provider>
  </div>
}

export interface TabItem {
  id: string
  label: ReactNode
  content: ReactNode
  disabled?: boolean
}

type TabChoice = Omit<TabItem, 'content'>

export interface TabsProps extends Omit<ComponentPropsWithRef<'div'>, 'children'> {
  readingScope?: string
  items: readonly TabItem[]
  footer?: ReactNode
  actions?: ReactNode
  value?: string
  defaultValue?: string
  onValueChange?: (value: string) => void
}

interface TabIndicatorRect {
  x: number
  y: number
  w: number
  h: number
}

/** 计算水平方向键与首尾键的目标，轮转时跳过已禁用的项。 */
export function tabForKey(items: readonly TabChoice[], current: string, key: string, rtl: boolean): string | undefined {
  const enabled = items.filter(item => !item.disabled)
  if (key === 'Home') return enabled[0]?.id
  if (key === 'End') return enabled.at(-1)?.id
  if (key !== 'ArrowLeft' && key !== 'ArrowRight') return undefined
  const index = enabled.findIndex(item => item.id === current)
  if (index < 0) return undefined
  const direction = (key === 'ArrowRight') !== rtl ? 1 : -1
  return enabled[(index + direction + enabled.length) % enabled.length]?.id
}

/** Route links and tab buttons use the same measured indicator, including wrapped rows. */
export function useTabIndicator<ElementType extends HTMLElement>(
  selectedId: string | undefined, layoutKey: ReactNode,
  selector = ':scope > [aria-selected="true"], :scope > [aria-current="page"]',
  choices: string | false = ':scope > button, :scope > a[href]',
) {
  const listRef = useRef<ElementType>(null)
  const [indicator, setIndicator] = useState<TabIndicatorRect | null>(null)

  useLayoutEffect(() => {
    const list = listRef.current
    if (!list || choices === false) return
    const wheelSelector = choices
    let distance = 0
    let lastWheel = -Infinity
    let lastChange = -Infinity
    function wheel(event: WheelEvent) {
      if (!list || event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return
      const delta = Math.abs(event.deltaX) > Math.abs(event.deltaY) ? event.deltaX : event.deltaY
      const active = list.querySelector(selector)
      if (!active || !delta) return
      const tabs = Array.from(list.querySelectorAll<HTMLElement>(wheelSelector))
        .filter(tab => tab.getClientRects().length && !tab.matches(':disabled') &&
          (active.contains(tab) || tab.getAttribute('aria-disabled') !== 'true'))
      const index = tabs.findIndex(tab => active.contains(tab))
      const next = tabs[index + Math.sign(delta)]
      if (index < 0 || !next) return
      event.preventDefault()
      // 合并触控板的连续小位移，避免一次滑动跨过多个分区。
      if (event.timeStamp - lastWheel > 150 || distance * delta < 0) distance = 0
      lastWheel = event.timeStamp
      if (lastWheel - lastChange < 120) return
      distance += delta
      if (event.deltaMode === 0 && Math.abs(distance) < 32) return
      distance = 0
      lastChange = lastWheel
      if (active.contains(document.activeElement)) next.focus({ preventScroll: true })
      next.scrollIntoView({ block: 'nearest', inline: 'nearest', container: 'nearest' } as ScrollIntoViewOptions)
      next.click()
    }
    list.addEventListener('wheel', wheel, { passive: false })
    return () => list.removeEventListener('wheel', wheel)
  }, [selector, choices])

  useLayoutEffect(() => {
    const list = listRef.current
    if (!list) return
    const measure = () => {
      const active = list.querySelector<HTMLElement>(selector)
      if (!active || active.offsetWidth <= 0 || active.offsetHeight <= 0) {
        setIndicator(null)
        return
      }
      const next = { x: active.offsetLeft, y: active.offsetTop, w: active.offsetWidth, h: active.offsetHeight }
      // 分组列表中的选中行可能相对组容器定位。
      for (let parent = active.offsetParent; parent instanceof HTMLElement && parent !== list; parent = parent.offsetParent) {
        next.x += parent.offsetLeft + parent.clientLeft
        next.y += parent.offsetTop + parent.clientTop
      }
      setIndicator(prev => (prev && prev.x === next.x && prev.y === next.y && prev.w === next.w && prev.h === next.h) ? prev : next)
    }
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(measure)
    observer.observe(list)
    return () => observer.disconnect()
  }, [selectedId, layoutKey, selector])

  const indicatorStyle = indicator ? {
    '--tab-indicator-x': `${indicator.x}px`,
    '--tab-indicator-y': `${indicator.y}px`,
    '--tab-indicator-w': `${indicator.w}px`,
    '--tab-indicator-h': `${indicator.h}px`,
  } as CSSProperties : undefined

  return { ref: listRef, style: indicatorStyle, 'data-tab-indicator-ready': indicator ? 'true' : undefined }
}

/** Share roving focus, visual selection and the indicator across local and routed tabs. */
type TabStripProps = {
  links: true
  items: readonly { id: string; label: string }[]
  current: string
  label: string
} | {
  links?: false
  items: readonly TabChoice[]
  current?: string
  select: (id: string) => void
  label?: string
  labelledBy?: string
  tabId: (id: string) => string
  panelId: (id: string) => string
}

export function TabStrip(props: TabStripProps) {
  const { items, current, label } = props
  const indicator = useTabIndicator<HTMLDivElement>(current, items.length)
  if (props.links) return <nav {...indicator} className="ui-tab-list" aria-label={label}>
    <span className="ui-tab-indicator" aria-hidden="true" />
    {props.items.map(({ id, label }) => <Destination key={id} to={id}
      active={id === current}>{label}</Destination>)}
  </nav>
  const { select, labelledBy, tabId, panelId } = props
  return <div {...indicator} role="tablist" aria-label={label} aria-labelledby={labelledBy} className="ui-tab-list">
    <span className="ui-tab-indicator" aria-hidden="true" />
    {props.items.map(item => <button key={item.id} className="ui-tab" id={tabId(item.id)}
      type="button" role="tab" aria-selected={item.id === current} aria-controls={panelId(item.id)}
      tabIndex={item.id === current ? 0 : -1} disabled={item.disabled} onClick={() => select(item.id)}
      onKeyDown={event => {
        const tab = event.currentTarget
        const key = event.key
        const rtl = ['ArrowLeft', 'ArrowRight'].includes(key) && getComputedStyle(tab).direction === 'rtl'
        const next = tabForKey(items, item.id, key, rtl)
        if (next === undefined) return
        event.preventDefault()
        tab.ownerDocument.getElementById(tabId(next))?.focus()
        select(next)
      }}>{item.label}</button>)}
  </div>
}

/** 水平页签，方向键移动焦点时同步打开对应内容。 */
export function Tabs({
  items, value, defaultValue, onValueChange, footer, actions, className, readingScope,
  'aria-label': label, 'aria-labelledby': labelledBy, ...props
}: TabsProps) {
  const outlet = useContext(PanelContext)
  const prefix = useId()
  const [localValue, setLocalValue] = useState(defaultValue)
  const current = value ?? localValue
  const selected = items.find(item => item.id === current && !item.disabled) ?? items.find(item => !item.disabled)
  const tabId = (id: string) => `${prefix}-tab-${id}`
  const panelId = (id: string) => `${prefix}-panel-${id}`

  const previous = useRef(selected?.id)
  const active = useRef<HTMLDivElement>(null)
  useReadingPosition(active, outlet && selected && readingScope !== undefined
    ? JSON.stringify(['tabs', label, selected.id, readingScope]) : undefined, 'switch')
  useLayoutEffect(() => {
    const changed = selected?.id !== previous.current
    previous.current = selected?.id
    if (changed && active.current) return revealPanel(active.current)
  }, [selected?.id])

  function select(id: string) {
    if (id === selected?.id) return
    if (value === undefined) setLocalValue(id)
    onValueChange?.(id)
  }

  const panels = items.map(item => (
    <div key={item.id} ref={selected?.id === item.id ? active : undefined} id={panelId(item.id)} role="tabpanel" aria-labelledby={tabId(item.id)}
      hidden={item.id !== selected?.id} tabIndex={0} className="ui-tab-panel">
      {item.content}
    </div>
  ))

  const strip = <TabStrip items={items} current={selected?.id} label={label} labelledBy={labelledBy}
    tabId={tabId} panelId={panelId} select={select} />
  return (
    <div {...props} className={uiClassName('ui-tabs', className)}>
      {actions ? <Inline className="ui-tabs-header" justify="between">{strip}{actions}</Inline> : strip}
      {/* 工作台仅在滚动面板外绘制边缘，内嵌页签跟随正文滚动。 */}
      {outlet ? <PanelContext.Provider value={null}><ScrollEdge>{panels}</ScrollEdge></PanelContext.Provider> : panels}
      {footer && <div data-tabs-footer>{footer}</div>}
    </div>
  )
}
