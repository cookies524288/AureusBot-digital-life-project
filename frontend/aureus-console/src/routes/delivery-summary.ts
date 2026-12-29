import type { TimelineRecord } from './timeline-data'

type Status = 'running' | 'done' | 'partial' | 'failed' | 'cancelled' | 'unknown'
type Outcome = 'delivered' | 'failed' | 'cancelled'
type Summary = {
  id: string
  label: string
  status: Status
  records: TimelineRecord[]
  counts?: { confirmed: number; expected: number; failed: number; cancelled: number; pending: number }
}

const cancellationReasons = new Set([
  '还在等待的回复分段已取消，未投递。',
  'QQ 队列中的发送已取消，未投递这段回复。',
])

function positive(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value > 0
}

function describe(reply: number, records: TimelineRecord[]): Summary {
  const parts = new Map<number, Outcome>()
  const id = String(reply)
  const unknown: Summary = { id, label: '回执不全', status: 'unknown', records }
  let total: number | undefined
  for (const record of records) {
    const { segment, segment_total: count, reconciled_after_restart: interrupted } = record.metadata
    if (interrupted) continue
    // Standalone non-text actions have no numbered segment.
    const unnumbered = segment == null && count == null
    let part = 0
    if (!unnumbered) {
      if (!positive(count) || !positive(segment) || segment > count || (total && count !== total)) return unknown
      part = segment
      total = count
    }
    const reason = record.content.replace(/^第 [0-9]+\/[0-9]+ 段：/, '')
    const outcome = record.event_type === 'reply_delivered' ? 'delivered'
      : cancellationReasons.has(reason) ? 'cancelled' : 'failed'
    if (parts.has(part) && parts.get(part) !== outcome) return unknown
    parts.set(part, outcome)
  }
  for (const { metadata } of records) {
    if (!metadata.reconciled_after_restart) continue
    if (!Array.isArray(metadata.missing_segments)) return unknown
    for (const part of metadata.missing_segments) {
      if (!positive(part) || !total || part > total || (parts.has(part) && parts.get(part) !== 'failed')) return unknown
      parts.set(part, 'failed')
    }
    if (metadata.missing_nontext) {
      if (parts.get(0) === 'delivered') return unknown
      parts.set(0, 'failed')
    }
  }
  const plannedEmoji = records.some(record => record.metadata.planned_emoji === true)
  if (plannedEmoji && !total) return unknown
  const expected = (total ?? 0) + Number(parts.has(0) || plannedEmoji)
  if (!expected) return unknown
  const outcomes = [...parts.values()]
  const confirmed = outcomes.filter(value => value === 'delivered').length
  const cancelled = outcomes.filter(value => value === 'cancelled').length
  const failed = outcomes.length - confirmed - cancelled
  const pending = expected - outcomes.length
  // A gap can mean a truncated page. Never infer a success or failure for it.
  const gap = pending > 0 && [...parts.keys()].some(part => part > parts.size - Number(parts.has(0)))
  const status: Status = gap ? 'unknown' : pending ? 'running' : confirmed === expected ? 'done'
    : confirmed ? 'partial' : failed ? 'failed' : 'cancelled'
  const delivered = !total ? '非文字动作已送达' : parts.has(0) ? '全部送达' : '文字分段全部送达'
  const label = { unknown: '回执不全', running: '投递中', done: delivered, partial: '部分送达', failed: '投递失败', cancelled: '已取消' }[status]
  return { id, status, label, records, counts: { confirmed, expected, failed, cancelled, pending } }
}

export function deliverySummaries(receipts: TimelineRecord[]): Summary[] {
  const groups = new Map<number, TimelineRecord[]>()
  const unidentified: TimelineRecord[] = []
  for (const record of receipts) {
    const id = record.metadata.reply_id
    if (!positive(id)) { unidentified.push(record); continue }
    const group = groups.get(id) ?? []
    group.push(record)
    groups.set(id, group)
  }
  const summaries = [...groups].sort(([a], [b]) => a - b).map(([id, records]) => describe(id, records))
  if (unidentified.length) summaries.push({ id: 'unknown', status: 'unknown', label: '缺少回复编号', records: unidentified })
  return summaries
}

/** An individual reply can finish before its siblings. Keep the strongest outstanding state visible. */
export function deliveryOutcome(summaries: Summary[]) {
  const any = (status: Status) => summaries.some(item => item.status === status)
  if (any('unknown')) return { title: '回执不全', tone: 'error' } as const
  if (any('running')) return { title: '等待投递回执', tone: 'running' } as const
  if (any('partial') || (any('done') && (any('failed') || any('cancelled')))) {
    return { title: '部分送达', tone: 'error' } as const
  }
  if (any('failed')) return { title: '投递失败', tone: 'error' } as const
  if (any('cancelled')) return { title: '已取消', tone: 'cancelled' } as const
  if (any('done')) {
    const onlyText = summaries.every(item => item.label === '文字分段全部送达')
    const title = onlyText ? '文字已送达' : summaries.length === 1 ? summaries[0].label : '全部送达'
    return { title, tone: 'success' } as const
  }
}
