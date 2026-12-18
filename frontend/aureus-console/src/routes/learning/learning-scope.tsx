import { useSyncExternalStore, type ReactNode } from 'react'

import { Card, Disclosure } from '../../ui'

const narrowScope = '(max-width: 820px)'

function subscribeWidth(notify: () => void) {
  const media = matchMedia(narrowScope)
  media.addEventListener('change', notify)
  return () => media.removeEventListener('change', notify)
}

/** Keep the selected source visible when its directory collapses above mobile results. */
export function LearningScope({ title, summary, current, children }: {
  title: string; summary: string; current: string; children: ReactNode
}) {
  const narrow = useSyncExternalStore(subscribeWidth, () => matchMedia(narrowScope).matches, () => false)
  return <Card className="learning-scope-panel">
    {narrow ? <Disclosure summary={`${title} · ${current}`}>{children}</Disclosure>
      : <>
        <div className="learning-scope-heading"><strong>{title}</strong><span>{summary}</span></div>
        {children}
      </>}
  </Card>
}
