import type { ComponentPropsWithRef } from 'react'

import { uiClassName } from './class-name'

export interface InlineProps extends ComponentPropsWithRef<'div'> {
  gap?: 'xs' | 'sm' | 'md' | 'lg'
  align?: 'center' | 'start' | 'end' | 'baseline' | 'stretch'
  justify?: 'start' | 'end' | 'center' | 'between'
  wrap?: boolean
}

/** 横向排列控件，默认允许在空间不足时换行。 */
export function Inline({ gap = 'md', align = 'center', justify = 'start', wrap = true, className, ...props }: InlineProps) {
  return <div {...props} className={uiClassName('ui-inline', className)} data-gap={gap} data-align={align}
    data-justify={justify} data-wrap={wrap ? '' : undefined} />
}
