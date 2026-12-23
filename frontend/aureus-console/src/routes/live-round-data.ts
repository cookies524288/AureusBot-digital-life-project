import { typedGet, type EndpointResponse } from '../lib/typed-api'

export type LiveRound = NonNullable<EndpointResponse<'GET /api/live-round'>['round']>

export function readLiveRound(signal: AbortSignal, conversation?: LiveRound['conversation']) {
  return typedGet('/api/live-round', { signal, query: { conversation: JSON.stringify(conversation) } })
}
