import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'

import { Button } from './Button'
import { Input } from './Input'
import { Text } from './Composites'
import { Icon, type IconProps } from './icons/Icon'
import './picker.css'

export interface PickerOption {
  value: string
  label: string
  group?: string
  description?: string
  disabled?: boolean
}

export interface PickerProps {
  label: string
  variant?: 'select'
  icon?: IconProps['name']
  searchLabel: string
  listLabel: string
  empty: ReactNode
  options: readonly PickerOption[]
  value?: string
  onOpen?: () => void
  onChoose: (value: string) => void
  preferExact?: boolean
  disabled?: boolean
}

/** Keep keyboard order identical to the displayed groups, even when the input is interleaved. */
export function pickerGroups(options: readonly PickerOption[], search: string, preferExact = false) {
  const term = search.trim()
  const query = term.toLowerCase()
  const groups = new Map<string, PickerOption[]>()
  const rank = (item: PickerOption) => item.label === term ? 0 : item.label.toLowerCase() === query ? 1 : 2
  const ordered = preferExact && query ? [...options].sort((a, b) => rank(a) - rank(b)) : options
  for (const item of ordered) {
    if (query && ![item.label, item.value, item.group, item.description].some(text => text?.toLowerCase().includes(query))) continue
    const key = item.group ?? ''
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key)!.push(item)
  }
  return groups
}

export function PickerPanel({ id, label, header, children, empty }: {
  id: string
  label: string
  header: ReactNode
  children: ReactNode
  empty?: ReactNode
}) {
  return <div className="ui-picker-panel">
    {header}
    <div id={id} role="listbox" aria-label={label}>{children}</div>
    {typeof empty === 'string' ? <Text role="status">{empty}</Text> : empty}
  </div>
}

export function Picker({ label, variant, icon, searchLabel, listLabel, empty, options, value,
  onOpen, onChoose, disabled, preferExact }: PickerProps) {
  const select = variant === 'select'
  const selected = select && value ? options.find(item => item.value === value)?.label ?? value : label
  const id = useId()
  const root = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const search = useRef<HTMLInputElement>(null)
  const [expanded, expand] = useState(false)
  const [query, setQuery] = useState('')
  const [highlight, setHighlight] = useState<string>()
  const open = expanded && !disabled
  if (expanded && disabled) expand(false)
  const groups = pickerGroups(open ? options : [], query, preferExact)
  const enabled = [...groups.values()].flat().filter(item => !item.disabled)
  const active = enabled.findIndex(item => item.value === highlight)
  const optionId = (index: number) => `${id}-${index}`
  const current = enabled[active] && optionId(active)

  useEffect(() => {
    if (!open) return
    search.current?.focus()
    const outside = (event: PointerEvent) => {
      if (event.target instanceof Node && !root.current?.contains(event.target)) expand(false)
    }
    document.addEventListener('pointerdown', outside)
    return () => document.removeEventListener('pointerdown', outside)
  }, [open])
  useEffect(() => {
    // A catalog fetched on open can grow after the search input has received focus.
    if (open && select) search.current?.parentElement?.scrollIntoView({ block: 'nearest' })
  }, [open, select, options.length])
  useEffect(() => {
    if (current) document.getElementById(current)?.scrollIntoView({ block: 'nearest' })
  }, [current])

  function show() {
    setQuery('')
    setHighlight(undefined)
    expand(true)
    onOpen?.()
  }
  function close() {
    expand(false)
    trigger.current?.focus()
  }
  function choose(item: PickerOption) {
    onChoose(item.value)
    close()
  }
  function handleKey(event: KeyboardEvent<HTMLInputElement>) {
    if (event.nativeEvent.isComposing) return
    if (event.key === 'Tab') { close(); return }
    if (!['ArrowDown', 'ArrowUp', 'Enter', 'Escape'].includes(event.key)) return
    event.preventDefault()
    event.stopPropagation()
    if (event.key === 'Escape') close()
    else if (event.key === 'Enter') {
      const match = enabled[highlight === undefined ? 0 : active]
      if (match) choose(match)
    } else if (enabled.length) {
      const index = event.key === 'ArrowDown' ? Math.min(active + 1, enabled.length - 1)
        : active < 0 ? enabled.length - 1 : Math.max(0, active - 1)
      setHighlight(enabled[index].value)
    }
  }

  let index = 0
  return <div className="ui-picker" ref={root} data-variant={variant} onBlur={event => {
    if (event.relatedTarget instanceof Node && !event.currentTarget.contains(event.relatedTarget)) expand(false)
  }}>
    <Button data-motion-press="none" ref={trigger} aria-expanded={open} aria-haspopup="listbox"
      aria-label={select ? label : undefined} aria-description={select && value ? selected : undefined}
      onKeyDown={event => {
        if (!select || open || event.key !== 'ArrowDown') return
        event.preventDefault()
        show()
      }}
      aria-controls={open ? id : undefined} disabled={disabled}
      onClick={open ? close : show}>{icon && <Icon name={icon} />}{selected}</Button>
    {open && <PickerPanel id={id} label={listLabel} empty={!groups.size && empty}
      header={<Input ref={search} type="search" role="combobox" aria-label={searchLabel} aria-autocomplete="list"
        placeholder={select ? searchLabel : undefined} aria-expanded="true" aria-controls={id}
        aria-activedescendant={current} value={query} onKeyDown={handleKey}
        onChange={event => { setQuery(event.target.value); setHighlight(undefined) }} />}>
      {[...groups].map(([group, items]) => <div key={group} role={group ? 'group' : 'presentation'} aria-label={group || undefined}>
        {group && <strong>{group}</strong>}
        {items.map(item => {
          const position = item.disabled ? undefined : index++
          return <Button variant="ghost" data-motion-press="none" key={item.value} role="option" tabIndex={-1}
            disabled={item.disabled} id={position == null ? undefined : optionId(position)} aria-selected={item.value === value}
            data-active={position === active || undefined} onMouseDown={event => event.preventDefault()} onClick={() => choose(item)}>
            {select && item.value === value && <Icon name="check" />}
            {item.label}{item.description && <small>{item.description}</small>}
          </Button>
        })}
      </div>)}
    </PickerPanel>}
  </div>
}
