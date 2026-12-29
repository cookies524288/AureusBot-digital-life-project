import { createContext, type ComponentPropsWithRef } from 'react'

import { uiClassName } from './class-name'

/** A route error can replace the whole shell or just the contents of its frame. */
export const PageFrameContext = createContext(false)

export interface PageFrameProps extends ComponentPropsWithRef<'div'> {
  width?: 'standard' | 'wide' | 'full'
  bleed?: boolean
}

/** 用统一的页边距和版心承载页面内容。 */
export function PageFrame({ width = 'standard', bleed = false, className, ...props }: PageFrameProps) {
  return <PageFrameContext value={true}>
    <div {...props} className={uiClassName('ui-page-frame', className)}
      data-layout-width={width} data-layout-bleed={bleed ? 'true' : undefined} />
  </PageFrameContext>
}
