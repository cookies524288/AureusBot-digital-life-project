import type { ComponentPropsWithRef } from 'react'

import type { StatusTone } from './Badge'
import { uiClassName } from './class-name'

export type ProgressProps = ComponentPropsWithRef<'progress'> & { segmented?: boolean }

/** 原生进度条，省略 value 时显示不确定进度。 */
export function Progress({ className, segmented, ...props }: ProgressProps) {
  return <progress {...props} data-segmented={segmented || undefined} className={uiClassName('ui-progress', className)} />
}

/** 每一格与列表中的一项对应，文字计数和状态由调用方同时展示。 */
export function StatusStrip({ items }: { items: readonly { label: string; tone: StatusTone }[] }) {
  if (!items.length) return null
  return <div className="ui-status-strip" aria-hidden="true">
    {items.map(({ label, tone }, index) => <span key={index} data-tooltip={label} data-tone={tone} />)}
  </div>
}
