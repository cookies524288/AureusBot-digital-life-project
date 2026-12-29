import { createContext, useContext, useId, useLayoutEffect, useRef, useState, type ComponentPropsWithRef, type CSSProperties, type ReactNode } from 'react'

import { uiClassName } from './class-name'
import { Destination } from './NavItem'
import { revealPanel } from './motion/updates'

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
  useLayoutEffect(() => {
    if (parent?.current && panel.current) return revealPanel(panel.current)
  }, [parent])
  return <div ref={panel} id={id} className="ui-tab-panel" data-scrollable={scrollable || undefined}
    role={scrollable ? undefined : 'tabpanel'} aria-labelledby={labelledBy}>
    {title && <h2 className="ui-sr-only">{title}</h2>}
    {children}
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
  items: readonly TabItem[]
  footer?: ReactNode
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
export function useTabIndicator<ElementType extends HTMLElement>(selectedId: string | undefined, count: number) {
  const listRef = useRef<ElementType>(null)
  const [indicator, setIndicator] = useState<TabIndicatorRect | null>(null)

  useLayoutEffect(() => {
    const list = listRef.current
    if (!list) return
    const measure = () => {
      const active = list.querySelector<HTMLElement>(':scope > [aria-selected="true"], :scope > [aria-current="page"]')
      if (!active || active.offsetWidth <= 0 || active.offsetHeight <= 0) {
        setIndicator(null)
        return
      }
      const next = { x: active.offsetLeft, y: active.offsetTop, w: active.offsetWidth, h: active.offsetHeight }
      setIndicator(prev => (prev && prev.x === next.x && prev.y === next.y && prev.w === next.w && prev.h === next.h) ? prev : next)
    }
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(measure)
    observer.observe(list)
    return () => observer.disconnect()
  }, [selectedId, count])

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
  items, value, defaultValue, onValueChange, footer, className, 'aria-label': label, 'aria-labelledby': labelledBy, ...props
}: TabsProps) {
  const prefix = useId()
  const [localValue, setLocalValue] = useState(defaultValue)
  const current = value ?? localValue
  const selected = items.find(item => item.id === current && !item.disabled) ?? items.find(item => !item.disabled)
  const tabId = (id: string) => `${prefix}-tab-${id}`
  const panelId = (id: string) => `${prefix}-panel-${id}`

  const previous = useRef(selected?.id)
  const active = useRef<HTMLDivElement>(null)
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

  return (
    <div {...props} className={uiClassName('ui-tabs', className)}>
      <TabStrip items={items} current={selected?.id} label={label} labelledBy={labelledBy}
        tabId={tabId} panelId={panelId} select={select} />
      {items.map(item => (
        <div key={item.id} ref={selected?.id === item.id ? active : undefined} id={panelId(item.id)} role="tabpanel" aria-labelledby={tabId(item.id)}
          hidden={item.id !== selected?.id} tabIndex={0} className="ui-tab-panel">
          {item.content}
        </div>
      ))}
      {footer && <div data-tabs-footer>{footer}</div>}
    </div>
  )
}
