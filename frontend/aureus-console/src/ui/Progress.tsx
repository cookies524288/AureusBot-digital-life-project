import type { ComponentPropsWithRef } from 'react'

import { uiClassName } from './class-name'

export type ProgressProps = ComponentPropsWithRef<'progress'> & { segmented?: boolean }

/** 原生进度条，省略 value 时显示不确定进度。 */
export function Progress({ className, segmented, ...props }: ProgressProps) {
  return <progress {...props} data-segmented={segmented || undefined} className={uiClassName('ui-progress', className)} />
}
