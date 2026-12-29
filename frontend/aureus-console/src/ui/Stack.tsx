import type { ComponentPropsWithRef } from 'react'

import { uiClassName } from './class-name'

export interface StackProps extends ComponentPropsWithRef<'div'> {
  gap?: 'xs' | 'sm' | 'md' | 'lg' | 'section'
  align?: 'stretch' | 'start' | 'center' | 'end'
}

/** 用随密度变化的间距纵向排列内容。 */
export function Stack({ gap = 'md', align = 'stretch', className, ...props }: StackProps) {
  return <div {...props} className={uiClassName('ui-stack', className)} data-gap={gap} data-align={align} />
}
