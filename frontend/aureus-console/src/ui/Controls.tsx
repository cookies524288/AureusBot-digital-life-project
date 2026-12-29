import { useId, type ReactNode, type Ref } from 'react'

import { Button } from './Button'
import { SearchField } from './SearchField'

export interface CheckboxProps {
  label: string
  description?: string
  fixed?: boolean
  hideLabel?: boolean
  title?: string
  checked: boolean
  onCheckedChange: (checked: boolean) => void
  disabled?: boolean
  name?: string
  id?: string
}

export function Checkbox({ label, description, fixed, hideLabel, title, checked, onCheckedChange, disabled, name, id }: CheckboxProps) {
  return <label className={hideLabel ? 'ui-asset-pick' : 'ui-checkbox'} data-tooltip={title}
    data-option={description ? true : undefined} data-fixed={fixed || undefined}>
    <input type="checkbox" className={hideLabel ? 'ui-asset-check' : undefined}
      aria-label={hideLabel || description ? label : undefined} aria-description={title}
      id={id} name={name} disabled={fixed || disabled} checked={checked}
      onChange={event => onCheckedChange(event.currentTarget.checked)} />
    {!hideLabel && <span>{label}{description && <span>{description}</span>}</span>}
    {fixed && <span>必选</span>}
  </label>
}

export interface SelectableRowProps {
  label: string
  description?: string
  selected: boolean
  onSelect: () => void
  disabled?: boolean
  status?: ReactNode
  actions?: ReactNode
  buttonRef?: Ref<HTMLButtonElement>
}

/** Keep status and commands outside the selection button, including on narrow screens. */
export function SelectableRow({ label, description, selected, onSelect, disabled, status, actions, buttonRef }: SelectableRowProps) {
  const descriptionId = useId()
  return <div className="ui-selectable">
    <Button ref={buttonRef} variant={selected ? 'primary' : 'ghost'} disabled={disabled}
      aria-pressed={selected} aria-label={label} aria-describedby={description ? descriptionId : undefined} onClick={onSelect}>
      <span>{label}</span>
      {description && <span id={descriptionId}>{description}</span>}
    </Button>
    {status}
    {actions}
  </div>
}

export interface FilterBarProps {
  label: string
  value: string
  onValueChange: (text: string) => void
  placeholder?: string
  disabled?: boolean
  filters?: ReactNode
  actions?: ReactNode
}

export function FilterBar({ label, value, onValueChange, placeholder, disabled, filters, actions }: FilterBarProps) {
  return <div className="ui-filter-bar" role="search" aria-label={label}>
    <SearchField aria-label={label} value={value} placeholder={placeholder ?? label} disabled={disabled}
      onChange={event => onValueChange(event.currentTarget.value)} />
    {filters}
    {actions}
  </div>
}
