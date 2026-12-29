import type { ComponentPropsWithRef } from 'react'

import { uiClassName } from './class-name'

export interface DividerProps extends ComponentPropsWithRef<'hr'> {
  variant?: 'plain' | 'stitch'
}

/** 主题分隔线，可选用缝线材质。 */
export function Divider({ variant = 'plain', className, ...props }: DividerProps) {
  return <hr {...props} className={uiClassName('ui-divider', className)} data-variant={variant} />
}
