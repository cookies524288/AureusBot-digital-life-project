import type { ComponentPropsWithRef } from 'react'

import { uiClassName } from './class-name'

export type ProgressProps = ComponentPropsWithRef<'progress'>

/** 原生进度条，省略 value 时显示不确定进度。 */
export function Progress({ className, ...props }: ProgressProps) {
  return <progress {...props} className={uiClassName('ui-progress', className)} />
}
