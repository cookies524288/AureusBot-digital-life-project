import type { ComponentPropsWithRef } from 'react'

import { uiClassName } from './class-name'

export type TextareaProps = ComponentPropsWithRef<'textarea'> & { source?: boolean }

/** 原生多行输入框。 */
export function Textarea({ className, source, title, ...props }: TextareaProps) {
  return <textarea data-source={source || undefined} spellCheck={source ? false : undefined}
    data-tooltip={title} aria-description={title} {...props}
    className={uiClassName('ui-textarea', className)} />
}
