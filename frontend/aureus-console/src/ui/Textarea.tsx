import type { ComponentPropsWithRef } from 'react'

import { uiClassName } from './class-name'

export type TextareaProps = ComponentPropsWithRef<'textarea'>

/** 原生多行输入框。 */
export function Textarea({ className, ...props }: TextareaProps) {
  return <textarea {...props} className={uiClassName('ui-textarea', className)} />
}
