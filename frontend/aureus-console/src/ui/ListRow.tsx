import type { ComponentPropsWithRef, ReactNode } from 'react'

import { uiClassName } from './class-name'
import { useListUpdates } from './motion/updates'

export type ListRowProps = ComponentPropsWithRef<'li'> & { layout?: 'entry' | 'actions' }

export function RecordList({ children, label, layout = 'default' }: {
  children: ReactNode
  label: string
  layout?: 'default' | 'entries' | 'actions'
}) {
  const list = useListUpdates()
  return <ul className={layout === 'default' ? 'ui-resource-list' : 'ui-record-list'} ref={list}
    data-layout={layout} aria-label={label}>{children}</ul>
}

/** 数据列表中的独立条目，可包含链接或操作按钮。 */
export function ListRow({ className, layout, ...props }: ListRowProps) {
  return <li {...props} data-layout={layout} className={uiClassName('ui-list-row', className)} />
}
