import type { ComponentPropsWithRef } from 'react'

import { uiClassName } from './class-name'

export interface SelectProps extends Omit<ComponentPropsWithRef<'select'>, 'size'> {
  size?: 'sm' | 'md'
}

/** 原生下拉框，保留浏览器键盘操作并共用一套箭头。 */
export function Select({ size = 'md', className, ...props }: SelectProps) {
  return (
    <span className={uiClassName('ui-select-wrap', className)}>
      <select {...props} className={uiClassName('ui-select', size === 'sm' && 'ui-select-sm')} />
    </span>
  )
}
