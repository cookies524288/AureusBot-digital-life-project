import type { ComponentPropsWithRef } from 'react'

import { uiClassName } from './class-name'

export type InputProps = ComponentPropsWithRef<'input'>

/** 原生单行输入框。 */
export function Input({ className, ...props }: InputProps) {
  return <input {...props} className={uiClassName('ui-input', className)} />
}
