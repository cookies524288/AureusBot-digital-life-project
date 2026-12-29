import { cloneElement, isValidElement, useId, type ComponentPropsWithRef, type ReactNode } from 'react'

import { uiClassName } from './class-name'
import type { FieldControlProps } from './Field'

export interface FormRowProps extends ComponentPropsWithRef<'div'> {
  label: ReactNode
  htmlFor?: string
  description?: ReactNode
  error?: ReactNode
}

/** 在统一标签列对齐表单控件，窄屏时把标签移到控件上方。 */
export function FormRow(row: FormRowProps) {
  const { label, htmlFor, description, error, children, className, ...props } = row
  const generatedId = useId()
  const control = isValidElement<FieldControlProps>(children) && typeof children.type !== 'symbol' ? children : undefined
  const id = htmlFor ?? control?.props.id ?? (control ? generatedId : undefined)
  const descriptionId = description ? `${id ?? generatedId}-description` : undefined
  const errorId = error ? `${id ?? generatedId}-error` : undefined
  const describedBy = [control?.props['aria-describedby'], descriptionId, errorId].filter(Boolean).join(' ')

  return <div {...props} className={uiClassName('ui-form-row', className)}>
    {id ? <label className="ui-field-label" htmlFor={id}>{label}</label> : <span className="ui-field-label">{label}</span>}
    <div className="ui-form-row-control">
      {control ? cloneElement(control, { id, 'aria-describedby': describedBy || undefined,
        'aria-invalid': errorId ? true : control.props['aria-invalid'] }) : children}
      {descriptionId && <div className="ui-field-description" id={descriptionId}>{description}</div>}
      {'error' in row && <div className="ui-field-error" role={typeof error === 'string' ? 'alert' : undefined}
        id={errorId}>{error}</div>}
    </div>
  </div>
}
