import { Button, Input } from '../../ui'
import { Icon } from '../../ui/icons/Icon'
import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { availableModels } from './organ-data'
import type { ModelsView, Organ } from '../models/models-data'

export function BindingPicker({ view, name, organ, disabled, choose }: {
  view: ModelsView; name: string; organ: Organ; disabled: boolean; choose: (model: string) => void
}) {
  const id = useId()
  const [open, setOpen] = useState(false)
  const [search, setSearch] = useState('')
  const [active, setActive] = useState(-1)
  const trigger = useRef<HTMLButtonElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const { groups, models } = useMemo(() => {
    const models: string[] = []
    const groups = open ? availableModels(view, name, organ, search).map(group => ({
      ...group, models: group.models.map(model => {
        const index = models.length
        models.push(model.name)
        return { ...model, index }
      }),
    })) : []
    return { groups, models }
  }, [view, name, organ, search, open])
  const optionId = (index: number) => `${id}-${index}`
  function close() { setOpen(false); trigger.current?.focus() }
  function select(model: string) { close(); choose(model) }
  useEffect(() => { if (open) input.current?.focus() }, [open])
  useEffect(() => { if (disabled) setOpen(false) }, [disabled])
  useEffect(() => {
    if (open && active >= 0) document.getElementById(`${id}-${active}`)?.scrollIntoView({ block: 'nearest' })
  }, [active, id, open])
  return <div className="organ-picker" onBlur={event => {
    if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false)
  }}>
    <span className="ui-select-wrap"><Button data-motion-press="none" ref={trigger} type="button" aria-haspopup="listbox" aria-expanded={open} aria-controls={open ? id : undefined}
      disabled={disabled} onClick={() => { setOpen(!open); setSearch(''); setActive(-1) }}><Icon name="plus" />添加模型</Button></span>
    {open && !disabled && <div className="ui-picker-panel"><Input ref={input} type="search" role="combobox" aria-expanded="true"
      aria-label="搜索模型名称或模型厂商" placeholder="搜索模型名称或模型厂商" value={search} aria-controls={id}
      aria-activedescendant={active >= 0 ? optionId(active) : undefined} onChange={event => { setSearch(event.target.value); setActive(-1) }}
      onKeyDown={event => {
        if (event.nativeEvent.isComposing) return
        if (event.key === 'Tab') { close(); return }
        if (!['ArrowDown', 'ArrowUp', 'Enter', 'Escape'].includes(event.key)) return
        event.preventDefault(); event.stopPropagation()
        if (event.key === 'Escape') close()
        else if (models.length && event.key === 'Enter') select(models[Math.max(0, active)])
        else if (models.length) setActive(event.key === 'ArrowDown' ? Math.min(active + 1, models.length - 1)
          : active < 0 ? models.length - 1 : Math.max(0, active - 1))
      }} />
      <div id={id} role="listbox" aria-label="添加模型">{groups.map(group => <div role="group" aria-label={group.provider} key={group.provider}>
        <strong>{group.provider}</strong>{group.models.map(model => {
          const index = model.index
          return <Button variant="ghost" data-motion-press="none" key={model.name} id={optionId(index)} role="option" aria-selected="false" type="button" tabIndex={-1}
            data-active={active === index || undefined} onMouseDown={event => event.preventDefault()}
            onClick={() => select(model.name)}>{model.name}</Button>
        })}</div>)}{!models.length && <span role="status">没有匹配的模型</span>}</div></div>}
  </div>
}
