import { formatRecordTime } from '../timeline-data'
import type { ThreadMessage } from './inbox-data'

const clock = new Intl.DateTimeFormat('zh-CN', { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })

export function inboxTime(timestamp: string, today = new Date()): string {
  const date = new Date(timestamp)
  if (!Number.isFinite(date.getTime())) return ''
  if (date.toDateString() === today.toDateString()) return clock.format(date)
  return formatRecordTime(timestamp)
}

export function groupTitle(message: Pick<ThreadMessage, 'sender_group_title' | 'sender_group_level'>): string {
  const level = message.sender_group_level?.trim()
  const title = message.sender_group_title?.trim()
  return [level && (/^\d+$/.test(level) ? `LV${level}` : level), title].filter(Boolean).join(' ')
}
