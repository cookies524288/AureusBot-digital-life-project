import { cloneElement, useId, type AriaAttributes, type ComponentPropsWithRef, type ReactElement, type ReactNode } from 'react'

import { uiClassName } from './class-name'

export type FieldControlProps = Pick<AriaAttributes, 'aria-describedby' | 'aria-invalid'> & { id?: string }

export interface FieldProps extends ComponentPropsWithRef<'div'> {
  label: ReactNode
  description?: ReactNode
  error?: ReactNode
  children: ReactElement<FieldControlProps>
}

/** 将可见标签、帮助和校验错误关联到唯一的表单控件。 */
export function Field(field: FieldProps) {
  const { label, description, error, children, className, ...props } = field
  const generatedId = useId()
  const id = children.props.id ?? generatedId
  const descriptionId = description ? `${id}-description` : undefined
  const errorId = error ? `${id}-error` : undefined
  const describedBy = [children.props['aria-describedby'], descriptionId, errorId].filter(Boolean).join(' ')

  return (
    <div {...props} className={uiClassName('ui-field', className)}>
      <label className="ui-field-label" htmlFor={id}>{label}</label>
      {cloneElement(children, {
        id,
        'aria-describedby': describedBy || undefined,
        'aria-invalid': errorId ? true : children.props['aria-invalid'],
      })}
      {descriptionId && <div className="ui-field-description" id={descriptionId}>{description}</div>}
      {'error' in field && <div className="ui-field-error" role={typeof error === 'string' ? 'alert' : undefined}
        id={errorId}>{error}</div>}
    </div>
  )
}
