import { useLayoutEffect, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from 'react'

import { Badge } from './Badge'
import { useTabIndicator } from './Tabs'
import { Button, IconButton } from './Button'
import { Card } from './Card'
import { CardHeading } from './Composites'
import { Stack } from './Stack'
import { useListUpdates } from './motion/updates'
import { useReadingPosition } from './reading'
import './management.css'

interface Entry {
  id: string
  label: string
  subtitle?: string
  note?: ReactNode
  count?: number | string
  group?: string
}

export function DirectoryEntries({ label, items, selected, onSelect, empty, navigation, children }: {
  label: string
  items: readonly Entry[]
  selected?: string
  onSelect: (id: string) => void
  empty?: ReactNode
  navigation?: boolean
  children?: ReactNode
}) {
  const indicator = useTabIndicator<HTMLDivElement>(selected,
    items.map(item => item.id).join('|'), '.ui-directory-choice:is([aria-pressed="true"], [aria-current="true"])',
    navigation ? false : '.ui-directory-choice')
  useReadingPosition(indicator.ref, 'directory-list:' + label)
  const groups = new Map<string, Entry[]>()
  for (const item of items) {
    const group = item.group ?? ''
    if (!groups.has(group)) groups.set(group, [])
    groups.get(group)!.push(item)
  }
  function option({ id, label, subtitle, note, count, group }: Entry) {
    return <Button className="ui-directory-choice" key={id} title={subtitle} aria-pressed={navigation ? undefined : id === selected}
      aria-current={navigation && id === selected ? 'true' : undefined}
      aria-label={group ? group + ' ' + label : undefined} data-motion-press="none"
      variant="ghost" onClick={() => onSelect(id)}>
      <span>{label}{(subtitle || note) && <small>{subtitle}{note}</small>}</span>
      {count !== undefined && <Badge>{count}</Badge>}
    </Button>
  }
  return <div {...indicator} role={navigation ? 'navigation' : 'group'} aria-label={label} className="ui-editor-entries">
    <span className="ui-tab-indicator" aria-hidden="true" />
    {items.length ? [...groups].map(([name, entries]) => name
      ? <section key={name}><h3>{name}</h3>{entries.map(option)}</section>
      : entries.map(option)) : empty}
    {children}
  </div>
}

export interface DirectoryEditorProps {
  label: string
  title?: string
  items: readonly Entry[]
  selected?: string
  resultStatus?: string
  onSelect: (id: string) => void
  filters?: ReactNode
  actions?: ReactNode
  compact?: 'horizontal' | 'stacked'
  empty?: ReactNode
  children: ReactNode
}

/** Unlike DirectoryDetail, filters and the active editor remain available together. */
export function DirectoryEditor({ label, title, items, selected, resultStatus, onSelect, filters, actions,
  compact = 'horizontal', empty, children }: DirectoryEditorProps) {
  const editor = useRef<HTMLDivElement>(null)
  useReadingPosition(editor, selected === undefined ? undefined : JSON.stringify(['editor', label, selected]), 'switch')
  return <div ref={editor} className="ui-directory-editor">
    <div className="ui-editor-columns" data-compact={compact}>
      <Card className="ui-editor-sidebar">
        {title ? <CardHeading title={title} level={2} actions={actions} /> : actions}
        {filters}
        <DirectoryEntries label={label} items={items} selected={selected} onSelect={onSelect} empty={empty} />
      </Card>
      <Stack>
        {resultStatus !== undefined && <span role="status" data-directory-result className="ui-sr-only">{resultStatus}</span>}
        {children}
      </Stack>
    </div>
  </div>
}

export interface OrderedListProps {
  label: string
  items: readonly { id: string; label: string; problem?: string }[]
  empty?: ReactNode
  disabled?: boolean
  onMove: (from: number, to: number) => void
  onRemove: (index: number) => void
}

type Drag = { from: number; to: number; pointer?: number }

/** Treat the blank space at the end of each wrapped line as its last insertion point. */
export function insertionIndex(boxes: readonly Pick<DOMRect, 'top' | 'bottom' | 'left' | 'right'>[],
  from: number, x: number, y: number) {
  let row = 0
  let distance = Infinity
  for (const box of boxes) {
    const dy = Math.max(box.top - y, y - box.bottom, 0)
    if (dy < distance) {
      row = box.top
      distance = dy
    }
  }
  let slot = 0
  for (const box of boxes) {
    const center = (box.left + box.right) / 2
    if (box.top > row || (box.top === row && (x < center || (x === center && slot < from)))) break
    slot++
  }
  return slot > from ? slot - 1 : slot
}

export function OrderedList({ label, items, disabled, onMove, onRemove, empty }: OrderedListProps) {
  const list = useListUpdates<HTMLOListElement>()
  const [drag, setDrag] = useState<Drag>()
  const target = useRef<{ row: number; action: 'grip' | 'remove' }>(undefined)
  const order = JSON.stringify(items.map(item => item.id))
  useLayoutEffect(() => { setDrag(undefined) }, [disabled, order])
  useLayoutEffect(() => {
    const next = target.current
    target.current = undefined
    if (!next || !list.current) return
    const row = list.current.children[next.row]
    const focus = row?.querySelector<HTMLButtonElement>(`[data-order="${next.action}"]:enabled`) ?? list.current
    focus.focus()
  }, [order])

  function move(from: number, to: number) {
    setDrag(undefined)
    if (disabled || from === to) return
    target.current = { row: to, action: 'grip' }
    onMove(from, to)
  }

  function point(event: PointerEvent<HTMLButtonElement>, drop: boolean) {
    const root = list.current
    if (!root || disabled || drag?.pointer !== event.pointerId) return
    const { clientX: x, clientY: y } = event
    const area = root.getBoundingClientRect()
    const inside = x >= area.left && x <= area.right && y >= area.top && y <= area.bottom
    const to = inside
      ? insertionIndex(Array.from(root.children, chip => chip.getBoundingClientRect()), drag.from, x, y)
      : drag.from
    if (drop) move(drag.from, to)
    else if (drag.to !== to) setDrag({ ...drag, to })
  }

  function keyboard(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    if (event.key === 'Escape' && drag) {
      event.preventDefault()
      event.stopPropagation()
      setDrag(undefined)
      return
    }
    if (disabled || drag?.pointer !== undefined) return
    const position = drag?.to ?? index
    const positions: Record<string, number> = {
      ArrowLeft: position - 1, ArrowUp: position - 1, ArrowRight: position + 1, ArrowDown: position + 1,
      Home: 0, End: items.length - 1,
    }
    const to = positions[event.key]
    if (to === undefined) return
    event.preventDefault()
    if (to < 0 || to >= items.length) return
    if (drag) setDrag({ ...drag, to })
    else move(index, to)
  }

  return <><ol ref={list} tabIndex={-1} className="ui-ordered-list" aria-label={label}>
    {items.map(({ id, label, problem }, index) =>
      <li key={id} data-error={problem ? '' : undefined} data-dragging={drag?.from === index || undefined}
        data-insert={drag?.to !== index || drag.from === index ? undefined : drag.from < index ? 'after' : 'before'}>
        <Button variant="ghost" data-order="grip" aria-label={`排序 ${label}`}
          aria-pressed={drag?.from === index} aria-description="用方向键移动，空格预览，Esc 取消。"
          disabled={disabled || items.length < 2} data-motion-press="none"
          onPointerDown={event => {
            if (!event.isPrimary || event.button !== 0) return
            event.currentTarget.focus({ preventScroll: true })
            event.currentTarget.setPointerCapture(event.pointerId)
            setDrag({ from: index, to: index, pointer: event.pointerId })
          }}
          onPointerMove={event => point(event, false)} onPointerUp={event => point(event, true)}
          onPointerCancel={() => setDrag(undefined)} onLostPointerCapture={() => setDrag(undefined)}
          onBlur={() => setDrag(undefined)} onKeyDown={event => keyboard(event, index)}
          onClick={event => {
            if (event.detail !== 0) return
            if (drag) move(drag.from, drag.to)
            else setDrag({ from: index, to: index })
          }} />
        <span data-label="">{label}{problem && `（${problem}）`}</span>
        <IconButton icon="close" variant="ghost" label={`移除 ${label}`} disabled={disabled} data-order="remove"
          onClick={() => {
            target.current = { row: Math.min(index, items.length - 2), action: 'remove' }
            onRemove(index)
          }} />
      </li>)}
  </ol>
    <span className="ui-sr-only" role="status">
      {drag && items[drag.from] && `${items[drag.from].label}，第 ${drag.to + 1} 位`}
    </span>
    {!items.length && empty}</>
}

export function SourceBlock({ children }: { children: string }) {
  return <pre className="ui-source-block">{children}</pre>
}
