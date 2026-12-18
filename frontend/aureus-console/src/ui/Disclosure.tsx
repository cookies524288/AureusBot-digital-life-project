import type { ComponentPropsWithRef, ReactNode } from 'react'

import { uiClassName } from './class-name'

export interface DisclosureProps extends ComponentPropsWithRef<'details'> {
  summary: ReactNode
}

/** Native toggling lets controlled and uncontrolled disclosures share the same motion. */
export function Disclosure({ summary, children, className, ...props }: DisclosureProps) {
  return (
    <details {...props} className={uiClassName('ui-disclosure', className)}>
      <summary className="ui-disclosure-summary">{summary}</summary>
      <div className="ui-disclosure-content">{children}</div>
    </details>
  )
}
