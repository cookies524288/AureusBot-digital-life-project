import type { ComponentPropsWithRef } from 'react'

import { uiClassName } from './class-name'

export type ButtonGroupProps = ComponentPropsWithRef<'div'>

/** 并排展示一组相关操作。 */
export function ButtonGroup({ className, ...props }: ButtonGroupProps) {
  return <div role="group" {...props} className={uiClassName('ui-button-group', className)} />
}
