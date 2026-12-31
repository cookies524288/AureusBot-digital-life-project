import type { ComponentPropsWithRef } from 'react'

import { uiClassName } from './class-name'

export type PanelProps = ComponentPropsWithRef<'div'>

/** 承载一组工具或数据的面板。 */
export function Panel({ className, ...props }: PanelProps) {
  return <div data-surface-frame="panel">
    <div {...props} className={uiClassName('ui-panel', className)} />
  </div>
}
