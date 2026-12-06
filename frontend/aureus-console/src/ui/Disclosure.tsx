import type { ComponentPropsWithRef, ReactNode } from 'react'

import { uiClassName } from './class-name'

export interface DisclosureProps extends ComponentPropsWithRef<'details'> {
  summary: ReactNode
}

/** 局部展开内容，采用原生 details 键盘交互和展开语义。 */
export function Disclosure({ summary, children, className, ...props }: DisclosureProps) {
  return (
    <details {...props} className={uiClassName('ui-disclosure', className)}>
      <summary className="ui-disclosure-summary">{summary}</summary>
      <div className="ui-disclosure-content">{children}</div>
    </details>
  )
}
