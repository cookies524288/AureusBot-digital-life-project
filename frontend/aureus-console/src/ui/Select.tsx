import type { ComponentPropsWithRef } from 'react'

import { uiClassName } from './class-name'

export interface SelectOption {
  label: string
  value: string
  disabled?: boolean
  hidden?: boolean
}

export interface SelectProps extends Omit<ComponentPropsWithRef<'select'>, 'size'> {
  size?: 'sm' | 'md'
  options?: readonly SelectOption[]
  groups?: readonly { label: string; options: readonly SelectOption[] }[]
}

function option({ label, value, disabled, hidden }: SelectOption) {
  return <option key={value} value={value} disabled={disabled} hidden={hidden}>{label}</option>
}

/** 原生下拉框，保留浏览器键盘操作并共用一套箭头。 */
export function Select({ size = 'md', className, options, groups, children, title, ...props }: SelectProps) {
  const items = <>
    {options?.map(option) ?? children}
    {groups?.map(group => <optgroup key={group.label} label={group.label}>{group.options.map(option)}</optgroup>)}
  </>
  const separateRail = !props.multiple && typeof CSS !== 'undefined' &&
    CSS.supports('(appearance: base-select) and selector(::picker(select))')
  return (
    <span className={uiClassName('ui-select-wrap', className)}>
      <select data-tooltip={title} aria-description={title} {...props}
        className={uiClassName('ui-select', size === 'sm' && 'ui-select-sm')}>
        {separateRail ? <div data-select-options="">{items}</div> : items}
      </select>
    </span>
  )
}
