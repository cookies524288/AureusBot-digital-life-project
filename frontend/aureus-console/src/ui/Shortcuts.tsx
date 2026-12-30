import { Children, isValidElement, useLayoutEffect, useRef, useState,
  type ReactElement, type ReactNode, type PointerEvent } from 'react'
import './shortcuts.css'

type Cell = { x: number; y: number }
type Layout = Record<string, Cell>
const stepX = 104
const stepY = 112
const directions: Record<string, Cell> = {
  ArrowLeft: { x: -1, y: 0 }, ArrowRight: { x: 1, y: 0 },
  ArrowUp: { x: 0, y: -1 }, ArrowDown: { x: 0, y: 1 },
}

function readLayout(key?: string): Layout {
  if (!key || typeof window === 'undefined') return {}
  try {
    const data = JSON.parse(localStorage.getItem(key) ?? '{}') as Layout
    return Object.fromEntries(Object.entries(data).filter(([, cell]) =>
      Number.isSafeInteger(cell?.x) && Number.isSafeInteger(cell?.y)))
  } catch {
    return {}
  }
}

interface Placement {
  cell: Cell
  selected: boolean
  select: (active: boolean) => void
  move: (delta: Cell) => void
}

export interface DesktopIconProps {
  name: string
  label: string
  children: ReactNode
  onOpen: () => void
  expanded?: boolean
  onAlternate?: () => void
  hint?: string
  placement?: Placement
}

export function ShortcutGrid({ children, layoutKey }: { children: ReactNode; layoutKey?: string }) {
  const grid = useRef<HTMLDivElement>(null)
  const [selected, select] = useState<string | null>(null)
  const [layout, setLayout] = useState(() => readLayout(layoutKey))
  const [size, setSize] = useState({ columns: 1, rows: 3 })
  useLayoutEffect(() => {
    const element = grid.current!
    const observer = new ResizeObserver(([entry]) => {
      setSize({ columns: Math.max(1, Math.floor(entry.contentRect.width / stepX)),
        rows: Math.max(1, Math.floor(entry.contentRect.height / stepY)) })
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  const icons = Children.toArray(children).filter((child): child is ReactElement<DesktopIconProps> => isValidElement<DesktopIconProps>(child))
  const { columns } = size
  const rows = Math.max(size.rows, Math.ceil(icons.length / columns))
  const visible: Layout = {}
  const occupied = new Map<number, string>()
  // 窄屏只调整显示位置，用户主动移动后才写入布局。
  function slot({ x, y }: Cell) {
    return Math.max(0, Math.min(rows - 1, y)) * columns + Math.max(0, Math.min(columns - 1, x))
  }
  function cellAt(index: number) {
    return { x: index % columns, y: Math.floor(index / columns) }
  }
  for (const { props: { name } } of icons) {
    const saved = layout[name]
    if (saved && !occupied.has(slot(saved))) {
      occupied.set(slot(saved), name)
      visible[name] = cellAt(slot(saved))
    }
  }
  for (const { props: { name } } of icons) {
    if (visible[name]) continue
    let index = 0
    while (occupied.has(index)) index++
    occupied.set(index, name)
    visible[name] = cellAt(index)
  }

  function move(name: string, delta: Cell) {
    const origin = visible[name]
    const target = slot({ x: origin.x + delta.x, y: origin.y + delta.y })
    const other = occupied.get(target)
    if (other === name) return
    const next = { ...layout, ...visible, [name]: cellAt(target) }
    if (other) next[other] = origin
    setLayout(next)
    if (layoutKey) {
      try { localStorage.setItem(layoutKey, JSON.stringify(next)) }
      catch { console.warn('浏览器无法保存桌面布局，本次移动仅在当前页面有效。') }
    }
  }

  return <div ref={grid} className="ui-shortcuts" data-desktop={!!layoutKey}
    style={{ gridAutoColumns: stepX, gridAutoRows: stepY }}
    onPointerDown={event => { if (event.target === event.currentTarget) select(null) }}>
    {icons.map(icon => {
      const { name } = icon.props
      return <DesktopIcon {...icon.props} key={name} placement={{ cell: visible[name], selected: selected === name,
        select: active => select(active ? name : null), move: delta => move(name, delta) }} />
    })}
  </div>
}

export function DesktopIcon({ label, children, onOpen, expanded, onAlternate, hint, placement }: DesktopIconProps) {
  const press = useRef<{ id: number; x: number; y: number; start: number; touch: boolean; moved: boolean } | null>(null)
  const [offset, setOffset] = useState<Cell | null>(null)
  const suppress = useRef(false)
  function cancel() {
    press.current = null
    setOffset(null)
  }
  function drag(event: PointerEvent<HTMLButtonElement>) {
    const start = press.current
    if (!start || start.id !== event.pointerId) return
    const x = event.clientX - start.x, y = event.clientY - start.y
    if (!start.moved && Math.hypot(x, y) < 6) return
    start.moved = true
    suppress.current = true
    setOffset({ x, y })
  }
  const cell = placement?.cell
  return <button type="button" className="ui-desktop-icon" aria-label={label} aria-pressed={placement?.selected}
    aria-expanded={expanded} aria-description={hint} data-dragging={!!offset}
    style={{ gridColumn: cell && cell.x + 1, gridRow: cell && cell.y + 1,
      translate: offset ? offset.x + 'px ' + offset.y + 'px' : undefined }}
    onPointerDown={event => {
      if (!event.isPrimary) return
      if (event.button === 2) suppress.current = false
      if (event.button !== 0) return
      placement?.select(true)
      suppress.current = false
      event.currentTarget.setPointerCapture(event.pointerId)
      press.current = { id: event.pointerId, x: event.clientX, y: event.clientY,
        start: event.timeStamp, touch: event.pointerType === 'touch', moved: false }
    }}
    onPointerMove={drag} onPointerCancel={cancel} onLostPointerCapture={cancel}
    onPointerUp={event => {
      const start = press.current
      if (start?.id !== event.pointerId) return
      cancel()
      if (start.moved) {
        placement?.move({ x: Math.round((event.clientX - start.x) / stepX),
          y: Math.round((event.clientY - start.y) / stepY) })
      } else if (start.touch) {
        suppress.current = true
        if (onAlternate && event.timeStamp - start.start >= 500) onAlternate()
        else onOpen()
      }
    }}
    onClick={event => {
      if (!event.detail || (!suppress.current && event.detail === 2)) onOpen()
    }}
    onContextMenu={event => {
      if (!onAlternate) return
      event.preventDefault()
      if (!press.current && !suppress.current) onAlternate()
    }}
    onKeyDown={event => {
      if (onAlternate && (event.key === 'ContextMenu' || (event.shiftKey && event.key === 'F10'))) {
        event.preventDefault()
        onAlternate()
        return
      }
      if (event.key === 'Escape') { cancel(); placement?.select(false) }
      const delta = directions[event.key]
      if (delta) {
        event.preventDefault()
        placement?.select(true)
        placement?.move(delta)
      }
    }}>
    {children}
  </button>
}
