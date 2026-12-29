import type { FormEventHandler, ReactNode, Ref } from 'react'

import { Field, type FieldProps } from './Field'
import { Inline } from './Inline'
import { Text } from './Composites'
import './editing.css'

export interface EditFormProps {
  id?: string
  ref?: Ref<HTMLFormElement>
  label?: string
  search?: boolean
  onSubmit: FormEventHandler<HTMLFormElement>
  children: ReactNode
  actions?: ReactNode
}

export function EditForm({ id, ref, label, search, onSubmit, children, actions }: EditFormProps) {
  return <form id={id} ref={ref} className={search ? 'ui-search-form' : 'ui-edit-form'}
    role={search ? 'search' : undefined} aria-label={label} onSubmit={onSubmit}>
    {children}
    {actions && <Inline justify="end" align="end">{actions}</Inline>}
  </form>
}

export interface FieldGroupProps {
  label: string
  hideLabel?: boolean
  description?: ReactNode
  id?: string
  disabled?: boolean
  ref?: Ref<HTMLFieldSetElement>
  children: ReactNode
}

/** Use native fieldset inheritance so a lock also covers controls added while pending. */
export function FieldGroup({ label, hideLabel, description, id, disabled, ref, children }: FieldGroupProps) {
  return <fieldset id={id} tabIndex={id ? -1 : undefined} ref={ref} className="ui-field-group" disabled={disabled}>
    <legend className={hideLabel ? 'ui-sr-only' : undefined}>{label}</legend>
    {description && <Text>{description}</Text>}
    {children}
  </fieldset>
}

export type OptionRowProps = Pick<FieldProps, 'label' | 'description' | 'children'>

export function FieldHeading({ label, htmlFor, actions }: { label: string; htmlFor: string; actions?: ReactNode }) {
  return <Inline justify="between">
    <label className="ui-field-label" htmlFor={htmlFor}>{label}</label>
    {actions}
  </Inline>
}

export function OptionRow({ label, description, children }: OptionRowProps) {
  return <Field className="ui-option-row" label={label} description={description}>{children}</Field>
}

export interface SettingRowProps {
  label: ReactNode
  children: ReactNode
  reset?: ReactNode
  feedback?: ReactNode
}

/** Keep reset next to the primary control and span long feedback below both. */
export function SettingRow({ label, children, reset, feedback }: SettingRowProps) {
  return <div className="ui-setting-row">
    <div className="ui-setting-label">{label}</div>
    <div className="ui-setting-control" data-reset={reset ? true : undefined}>
      {children}
      {reset}
      {feedback}
    </div>
  </div>
}

export function focusSetting(element: HTMLElement) {
  const row = element.closest<HTMLElement>('.ui-setting-row')
  row?.scrollIntoView({ block: 'center', inline: 'nearest' })
  if (row && element.matches(':disabled')) {
    row.tabIndex = -1
    row.focus({ preventScroll: true })
  } else {
    element.focus({ preventScroll: true })
  }
}

export function ParameterName({ name }: { name: string }) {
  return <code className="ui-edit-code">{name}</code>
}
