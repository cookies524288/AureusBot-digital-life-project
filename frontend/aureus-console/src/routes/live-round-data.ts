import { CancelledError, hashKey, type QueryClient, type QueryKey } from '@tanstack/react-query'

import { typedGet, type EndpointResponse } from '../lib/typed-api'
import { scopeId } from './inbox/inbox-data'
import type { TimelineRecord } from './timeline-data'

export type LiveRound = NonNullable<EndpointResponse<'GET /api/live-round'>['round']>

export const liveRoundFailureThreshold = 3

// A cold retry clears observer.error before settling. Count only completed reads of this key.
export function watchReadFailures(client: QueryClient, key: QueryKey,
  report: (error: Error | null, failures: number) => void) {
  const hash = hashKey(key)
  let failures = 0
  return client.getQueryCache().subscribe(event => {
    if (event.type !== 'updated' || event.query.queryHash !== hash) return
    const { action } = event
    if (action.type === 'success' && !action.manual) {
      failures = 0
      report(null, failures)
    } else if (action.type === 'error' && !(action.error instanceof CancelledError)) {
      report(action.error, ++failures)
    }
  })
}

// Older timeline events can omit both the counters and the submission sequence.
export type BackgroundTrace = Partial<Omit<NonNullable<LiveRound['background_images']>, 'status'>> & {
  status: string
  image_count: number
}

export function roundBackground(events: TimelineRecord[], live: LiveRound | null, anchor?: TimelineRecord) {
  const foreground = events.filter(event => event.event_type !== 'background_images').reverse()
  const latest = foreground.find(event => typeof event.metadata.image_submission_sequence === 'number')
  const active = live && !live.background_only
  const sequence = active ? live.image_submission_sequence : latest?.metadata.image_submission_sequence
  const route = foreground.find(event => event.metadata.recipient_id) ?? anchor
  const archived = route && scopeId({
    platform: route.channel, account_id: route.metadata.account_id, kind: route.metadata.message_type,
    recipient_id: route.metadata.recipient_id, temporary_group_id: route.metadata.temporary_group_id,
  })
  const scope = active ? scopeId(live.conversation) : archived ?? scopeId(live?.conversation)
  const matches = (candidate: BackgroundTrace) =>
    ((!live && !scope) || scopeId(candidate.conversation) === scope) &&
    ((!active && sequence === undefined) || sequence === candidate.submission_sequence)
  let trace: BackgroundTrace | undefined
  if (live?.background_images && matches(live.background_images)) trace = live.background_images
  for (const event of events) {
    if (event.event_type !== 'background_images') continue
    const candidate = event.metadata.background_images as BackgroundTrace | undefined
    if (!candidate || (candidate.round_id !== undefined && candidate.round_id !== event.round_id)) continue
    if (!matches(candidate)) continue
    // A late terminal event from a previous submission cannot replace the newer one.
    if ((candidate.submission_sequence ?? 0) >= (trace?.submission_sequence ?? 0)) trace = candidate
  }
  return trace
}

export function readLiveRound(signal: AbortSignal, conversation?: LiveRound['conversation']) {
  return typedGet('/api/live-round', { signal, query: { conversation: JSON.stringify(conversation) } })
}
