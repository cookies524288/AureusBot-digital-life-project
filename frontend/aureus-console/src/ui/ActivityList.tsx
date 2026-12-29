import type { ReactNode } from 'react'
import { useListUpdates } from './motion/updates'

export interface ActivityListProps {
  label: string
  items: readonly { id: number | string; title: ReactNode; dateTime: string; time: string }[]
}

export function Timestamp({ value, label }: { value: string; label: string }) {
  return <time dateTime={value}>{label}</time>
}

export function ActivityList({ label, items }: ActivityListProps) {
  const list = useListUpdates()
  return <ul className="ui-activity-list" aria-label={label} ref={list}>
    {items.map(item => <li key={item.id}>
      {typeof item.title === 'string' ? <span>{item.title}</span> : item.title}
      <Timestamp value={item.dateTime} label={item.time} />
    </li>)}
  </ul>
}
