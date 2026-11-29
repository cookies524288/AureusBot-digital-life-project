import { useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'

import { apiData } from '../../lib/api'
import type { ConsoleLive } from '../../lib/console-live'
import { RoundFlow } from '../overview'
import type { TimelinePage } from '../timeline-data'
import { conversationId, conversationScope, entryMatches, isAccessDenied } from './inbox-data'
import type { Conversation } from './inbox-data'

const activityTimeout = 5000

async function sample<T>(path: string, signal: AbortSignal) {
  return apiData<T>(path, { signal: AbortSignal.any([signal, AbortSignal.timeout(activityTimeout)]) })
}

export function InboxActivity({ entry, live, setTyping, onDenied }: {
  entry: Conversation; live: ConsoleLive; setTyping: (typing: boolean) => void; onDenied: (error: unknown) => void
}) {
  const client = useQueryClient()
  const identity = conversationId(entry)
  const [online, setOnline] = useState(false)
  const [roundTyping, setRoundTyping] = useState<boolean | null>(null)
  const [failureCount, setFailureCount] = useState(0)
  const scoped = new URLSearchParams({ conversation: JSON.stringify(entry.key) })
  const activityKey = ['inbox', 'activity', identity] as const
  const roundKey = ['inbox', 'live-round', identity] as const
  const archivedPath = `/api/timeline?hours=1&limit=60&${scoped}`
  const activity = useQuery({ queryKey: activityKey,
    queryFn: ({ signal }) => sample<TimelinePage & { background_images_running?: boolean }>(archivedPath, signal),
    refetchInterval: online ? false : 15_000 })
  const typingQuery = useQuery({ queryKey: ['inbox', 'typing', identity], enabled: !online || roundTyping === null,
    queryFn: ({ signal }) => sample<{ typing: boolean }>(`/api/inbox/typing?${conversationScope(entry.key)}`, signal),
    refetchInterval: online ? false : 1500, staleTime: 0 })
  const typing = roundTyping ?? typingQuery.data?.typing ?? false
  const sampleRound = typing || activity.data?.background_images_running === true
  const round = useQuery({ queryKey: roundKey, enabled: sampleRound, staleTime: 0,
    queryFn: ({ signal }) => sample<{ active: boolean; round: Parameters<typeof RoundFlow>[0]['live'] }>(`/api/live-round?${scoped}`, signal),
    refetchInterval: state => sampleRound && state.state.data?.active !== false && !isAccessDenied(state.state.error) ? 1000 : false })

  useEffect(() => setTyping(typing), [setTyping, typing])
  useEffect(() => {
    const failure = activity.error ?? round.error ?? typingQuery.error
    if (isAccessDenied(failure)) onDenied(failure)
  }, [activity.error, round.error, typingQuery.error, onDenied])
  useEffect(() => {
    setFailureCount(previous => activity.error || round.error ? previous + 1 : 0)
  }, [activity.error, round.error, activity.dataUpdatedAt, round.dataUpdatedAt])
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined
    function refresh() {
      if (document.hidden || !navigator.onLine || timer !== undefined) return
      timer = setTimeout(() => {
        timer = undefined
        void client.invalidateQueries({ queryKey: ['inbox', 'activity', identity] })
        void client.invalidateQueries({ queryKey: ['inbox', 'live-round', identity] })
      }, 200)
    }
    const unsubscribe = live.subscribe({
      onConnection(connected) { setOnline(connected); if (!connected) setRoundTyping(null) },
      onEvent(event) {
        if (event.topic === 'round') {
          const data = event.data as { active?: boolean; conversation?: unknown } | undefined
          setRoundTyping(data?.active === true && entryMatches(entry, data.conversation))
          refresh()
        }
        if (event.topic === 'timeline' || event.topic === 'resync') refresh()
      },
    })
    document.addEventListener('visibilitychange', refresh)
    return () => { clearTimeout(timer); unsubscribe(); document.removeEventListener('visibilitychange', refresh) }
  }, [client, identity, live])
  return <section className="inbox-activity" aria-label="Bot 活动">
    <h3>调用详情</h3>
    {activity.isPending && <p role="status">正在读取活动…</p>}
    {failureCount >= 3 && <p role="alert">实时读取失败。</p>}
    {activity.data && !isAccessDenied(activity.error) && <RoundFlow records={activity.data.records}
      live={sampleRound && round.data?.active && !isAccessDenied(round.error) ? round.data.round : null} />}
  </section>
}
