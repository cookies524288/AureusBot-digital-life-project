import type { ComponentPropsWithRef } from 'react'

import { uiClassName } from './class-name'

export type ListRowProps = ComponentPropsWithRef<'li'>

/** 数据列表中的独立条目，可包含链接或操作按钮。 */
export function ListRow({ className, ...props }: ListRowProps) {
  return <li {...props} className={uiClassName('ui-list-row ui-anim-item-enter', className)} />
}
