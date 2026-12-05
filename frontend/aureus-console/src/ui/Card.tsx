import type { ComponentPropsWithRef } from 'react'

import { uiClassName } from './class-name'

export type CardProps = ComponentPropsWithRef<'div'>

/** 带独立表面材质的内容卡片。 */
export function Card({ className, ...props }: CardProps) {
  return <div {...props} className={uiClassName('ui-card', className)} />
}
