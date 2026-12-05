import type { ComponentPropsWithRef } from 'react'

import { uiClassName } from './class-name'

export type StatusTone = 'neutral' | 'ok' | 'warn' | 'danger' | 'info' | 'accent'

export interface BadgeProps extends ComponentPropsWithRef<'span'> {
  tone?: StatusTone
}

/** 为简短的状态文字提供统一徽章材质。 */
export function Badge({ tone = 'neutral', className, ...props }: BadgeProps) {
  return <span {...props} className={uiClassName('ui-badge', className)} data-tone={tone} />
}
