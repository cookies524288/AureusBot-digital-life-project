import type { ComponentPropsWithRef } from 'react'

import { uiClassName } from './class-name'

export type InputProps = ComponentPropsWithRef<'input'>

/** 原生单行输入框。 */
export function Input({ className, title, ...props }: InputProps) {
  return <input data-tooltip={title} aria-description={title} {...props}
    className={uiClassName('ui-input', className)} />
}
