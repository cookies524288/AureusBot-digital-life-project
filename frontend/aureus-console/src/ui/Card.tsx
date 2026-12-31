import type { ComponentPropsWithRef } from 'react'

import { uiClassName } from './class-name'

export type CardProps = ComponentPropsWithRef<'div'> & (
  { variant: 'issue'; severity: 'warn' | 'error' } | { variant?: 'flush' | 'option' | 'accent' | 'preview' | 'summary' | 'task'; severity?: never }
)

/** 带独立表面材质的内容卡片。 */
export function Card({ className, variant, severity, role, ...props }: CardProps) {
  return <div data-surface-frame="card">
    <div {...props} role={variant === 'issue' ? 'article' : role}
      data-card="" data-variant={variant} data-level={severity} className={uiClassName('ui-card', className)} />
  </div>
}
