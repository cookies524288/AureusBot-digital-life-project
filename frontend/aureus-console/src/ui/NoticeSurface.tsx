import type { ComponentPropsWithRef } from 'react'

import type { StatusTone } from './Badge'
import { uiClassName } from './class-name'

export interface NoticeSurfaceProps extends ComponentPropsWithRef<'div'> {
  tone?: StatusTone
}

/** 通知材质壳，内容与是否自动消失由调用方控制。 */
export function NoticeSurface({ tone = 'info', className, ...props }: NoticeSurfaceProps) {
  return (
    <div role={tone === 'danger' ? 'alert' : 'status'} {...props}
      className={uiClassName('ui-notice-surface ui-anim-item-enter', className)} data-tone={tone} />
  )
}
