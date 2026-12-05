import type { ComponentPropsWithRef } from 'react'

import { uiClassName } from './class-name'

export type SectionProps = ComponentPropsWithRef<'section'>

/** 页面内具有独立主题的内容区段。 */
export function Section({ className, ...props }: SectionProps) {
  return <section {...props} className={uiClassName('ui-section', className)} />
}
