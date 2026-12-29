import type { ComponentPropsWithRef, CSSProperties } from 'react'

import { uiClassName } from './class-name'

export interface GridProps extends ComponentPropsWithRef<'div'> {
  columns?: 1 | 2 | 3 | 4
  minItemWidth?: string
  gap?: 'sm' | 'md' | 'lg'
}

/** 固定列数在窄屏收为单列，自适应模式按最小条目宽度排列。 */
export function Grid({ columns, minItemWidth, gap = 'md', className, style, ...props }: GridProps) {
  const gridStyle = { ...style, '--ui-grid-item-width': minItemWidth ?? '16em' } as CSSProperties
  return <div {...props} className={uiClassName('ui-grid', className)} data-gap={gap}
    data-columns={minItemWidth ? undefined : columns} style={gridStyle} />
}
