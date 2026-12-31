import { createContext, useContext, useId, useLayoutEffect, useRef, useState, useSyncExternalStore, type ReactNode, type Ref } from 'react'
import { useReadingPosition } from './reading'
import { Button } from './Button'
import { Card } from './Card'
import { CardHeading } from './Composites'
import { RegionFeedback, type RegionFeedbackProps } from './Feedback'
import { Disclosure } from './Disclosure'
import { ScrollEdge } from './ScrollEdge'
import './collection.css'

const narrow = '(max-width: 820px)'

function subscribeWidth(notify: () => void) {
  const media = matchMedia(narrow)
  media.addEventListener('change', notify)
  return () => media.removeEventListener('change', notify)
}

/** Keep filters and the list in the same reading pane when the directory collapses. */
export function Collection({ directory, children, balanced }: {
  directory: ReactNode; children: ReactNode; balanced?: boolean
}) {
  return <div className="ui-collection" data-balanced={balanced || undefined}>
    {directory}
    <div className="ui-collection-content">{children}</div>
  </div>
}

export function CollectionDirectory({ title, selection, status, children }: {
  title: string; selection: string; status?: ReactNode; children: ReactNode
}) {
  const collapse = useSyncExternalStore(subscribeWidth, () => matchMedia(narrow).matches, () => false)
  return <Card className="ui-collection-sidebar">
    {collapse ? <Disclosure summary={title + '（' + selection + '）'}>{children}</Disclosure>
      : <><CardHeading title={title} status={status} />{children}</>}
  </Card>
}

export function CollectionList({ label, readingKey, children }: { label: string; readingKey?: string; children: ReactNode }) {
  const list = useRef<HTMLElement>(null)
  useReadingPosition(list, readingKey)
  return <ScrollEdge><nav ref={list} className="ui-collection-list" aria-label={label}>{children}</nav></ScrollEdge>
}

export function CollectionOption({ label, description, count, active, onSelect, ref }: {
  label: string; description?: ReactNode; count: ReactNode; active: boolean; onSelect: () => void; ref?: Ref<HTMLButtonElement>
}) {
  return <Button data-motion-press="none" className="ui-collection-option" variant="ghost" ref={ref}
    aria-current={active ? 'true' : undefined} onClick={onSelect}>
    <span className="ui-collection-copy"><strong>{label}</strong>{description && <small>{description}</small>}</span>
    <span className="ui-collection-count">{count}</span>
  </Button>
}

export function CollectionFields({ children }: { children: ReactNode }) {
  return <div className="ui-collection-fields">{children}</div>
}

type PublishNotice = (message: string, kind: 'ok' | 'error', category: string, operation: string) => () => void
export const CollectionNotices = createContext<PublishNotice | null>(null)

/** Only resolved text goes to the deck. Interactive controls and read progress stay local. */
function useCollectionNotice(feedback?: RegionFeedbackProps) {
  const id = useId()
  const publish = useContext(CollectionNotices)
  const { message, phase, operation, action } = feedback ?? {}
  // Re-arm the same error after a deliberate retry, never on background polls.
  const [manual, setManual] = useState(false)
  useLayoutEffect(() => {
    if (!action?.pending) setManual(false)
  }, [action?.pending])
  const settled = phase !== 'idle' && phase !== 'pending' && !(manual && action?.pending)
  const receipt = typeof message === 'string' && settled ? message : ''
  useLayoutEffect(() => {
    if (!receipt || operation === undefined) return
    if (!publish) throw new Error('CollectionNotice 必须在 ToastHost 内使用。')
    return publish(receipt, phase === 'success' ? 'ok' : 'error', 'collection-' + id, operation)
  }, [publish, receipt, phase, operation, id])

  const local = typeof message === 'string' ? undefined : message
  if (!feedback || (!local && !feedback.action && !feedback.detail)) return null
  return <RegionFeedback {...feedback} compact message={local} action={action && {
    ...action, onClick: () => { setManual(true); action.onClick() },
  }} />
}

export function CollectionNotice(props: RegionFeedbackProps) {
  return useCollectionNotice(props)
}

/** A write and its subsequent refresh can finish with different outcomes. */
export function CollectionFeedback({ change, read }: {
  change?: RegionFeedbackProps
  read: RegionFeedbackProps
}) {
  const writeSlot = useCollectionNotice(change)
  const readSlot = useCollectionNotice(read)
  if (!writeSlot && !readSlot) return null
  return <div className="ui-collection-feedback">{writeSlot}{readSlot}</div>
}
