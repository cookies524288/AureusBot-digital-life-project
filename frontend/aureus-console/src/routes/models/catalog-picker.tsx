import { Button, Input } from '../../ui'
import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react'

export function CatalogPicker({ models, current, onChoose }: {
  models: string[]; current: string; onChoose: (identifier: string) => void
}) {
  const id = useId()
  const root = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const search = useRef<HTMLInputElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(-1)
  const matching = models.filter(name => name.toLowerCase().includes(query.trim().toLowerCase()))
  const option = (index: number) => `${id}-${index}`

  useEffect(() => {
    if (!open) return
    search.current?.focus()
    const pointer = (event: PointerEvent) => {
      if (event.target instanceof Node && !root.current?.contains(event.target)) setOpen(false)
    }
    document.addEventListener('pointerdown', pointer)
    return () => document.removeEventListener('pointerdown', pointer)
  }, [open])

  useEffect(() => {
    if (open && active >= 0) list.current?.children[active]?.scrollIntoView({ block: 'nearest' })
  }, [open, active])

  function close() {
    setOpen(false)
    trigger.current?.focus()
  }

  function choose(identifier: string) {
    onChoose(identifier)
    close()
  }

  function handleKey(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === 'Tab') { close(); return }
    if (!['ArrowDown', 'ArrowUp', 'Enter', 'Escape'].includes(event.key) || event.nativeEvent.isComposing) return
    event.preventDefault()
    event.stopPropagation()
    if (event.key === 'Escape') close()
    else if (event.key === 'Enter') {
      const identifier = matching[Math.max(0, active)]
      if (identifier !== undefined) choose(identifier)
    } else if (matching.length) {
      setActive(event.key === 'ArrowDown' ? Math.min(active + 1, matching.length - 1)
        : active < 0 ? matching.length - 1 : Math.max(0, active - 1))
    }
  }

  return <div className="models-catalog" ref={root} onBlur={event => {
    if (event.relatedTarget instanceof Node && !event.currentTarget.contains(event.relatedTarget)) setOpen(false)
  }}>
    <Button data-motion-press="none" ref={trigger} type="button" aria-expanded={open} aria-haspopup="listbox" aria-controls={open ? id : undefined}
      disabled={!models.length} onClick={() => {
        if (open) close()
        else { setQuery(''); setActive(models.indexOf(current)); setOpen(true) }
      }}>选择厂商模型</Button>
    {open && <div className="models-catalog-panel">
      <Input ref={search} type="search" role="combobox" aria-label="搜索厂商模型" aria-autocomplete="list" aria-expanded="true"
        aria-controls={id} aria-activedescendant={matching[active] === undefined ? undefined : option(active)} value={query}
        onChange={event => {
          const text = event.target.value
          setQuery(text)
          setActive(models.filter(name => name.toLowerCase().includes(text.trim().toLowerCase())).indexOf(current))
        }} onKeyDown={handleKey} />
      <div id={id} ref={list} className="models-catalog-options" role="listbox" aria-label="厂商可选模型">
        {matching.map((identifier, index) => <Button variant="ghost" data-motion-press="none" type="button" key={identifier} role="option" tabIndex={-1}
          id={option(index)} aria-selected={identifier === current} data-active={index === active || undefined}
          onMouseDown={event => event.preventDefault()} onClick={() => choose(identifier)}>{identifier}</Button>)}
      </div>
      {!matching.length && <p role="status">没有匹配的模型</p>}
    </div>}
  </div>
}
