import { useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'

import { apiData } from '../../lib/api'
import type { ConsoleLive } from '../../lib/console-live'
import { readLiveRound } from '../live-round-data'
import { RoundFlow } from '../round-flow'
import { ShellIcon } from '../../shell-icons'
import type { TimelinePage } from '../timeline-data'
import { conversationId, conversationScope, isAccessDenied, scopeId } from './inbox-data'
import type { Conversation } from './inbox-data'
import { activityAccessError, activityKeys, createActivityRefresh } from './inbox-activity-refresh'

const activityTimeout = 5000

function sampleSignal(signal: AbortSignal) {
  return AbortSignal.any([signal, AbortSignal.timeout(activityTimeout)])
}

async function sample<T>(path: string, signal: AbortSignal) {
  return apiData<T>(path, { signal: sampleSignal(signal) })
}

export function InboxActivity({ entry, live, setTyping, onDenied }: {
  entry: Conversation; live: ConsoleLive; setTyping: (typing: boolean) => void; onDenied: (error: unknown) => void
}) {
  const client = useQueryClient()
  const identity = conversationId(entry)
  const [online, setOnline] = useState(false)
  const [roundTyping, setRoundTyping] = useState<boolean | null>(null)
  const [typingRevision, setTypingRevision] = useState(0)
  const [failureCount, setFailureCount] = useState(0)
  const scoped = new URLSearchParams({ conversation: JSON.stringify(entry.key) })
  const [activityKey, roundKey] = activityKeys(identity)
  const archivedPath = `/api/timeline?hours=1&limit=60&include_reply_monologues=true&${scoped}`
  const activity = useQuery({ queryKey: activityKey,
    queryFn: ({ signal }) => sample<TimelinePage & { background_images_running?: boolean }>(archivedPath, signal),
    refetchInterval: online ? false : 15_000 })
  const typingQuery = useQuery({ queryKey: ['inbox', 'typing', identity, typingRevision], enabled: !online || roundTyping === null,
    queryFn: ({ signal }) => sample<{ typing: boolean }>(`/api/inbox/typing?${conversationScope(entry.key)}`, signal),
    refetchInterval: online ? false : 1500, staleTime: 0, gcTime: 0 })
  const typing = roundTyping ?? (!typingQuery.error && typingQuery.data?.typing === true)
  const sampleRound = typing || activity.data?.background_images_running === true
  const round = useQuery({ queryKey: roundKey, enabled: sampleRound, staleTime: 0,
    queryFn: ({ signal }) => readLiveRound(sampleSignal(signal), entry.key),
    refetchInterval: state => sampleRound && state.state.data?.active !== false && !isAccessDenied(state.state.error) ? 1000 : false })

  const accessError = activityAccessError(activity.error, round.error, typingQuery.error)
  useEffect(() => setTyping(!accessError && typing), [accessError, setTyping, typing])
  useEffect(() => {
    if (accessError) onDenied(accessError)
  }, [accessError, onDenied])
  useEffect(() => {
    setFailureCount(previous => activity.error || round.error ? previous + 1 : 0)
  }, [activity.error, round.error, activity.dataUpdatedAt, round.dataUpdatedAt])
  useEffect(() => {
    const updates = createActivityRefresh(client, identity)
    const unsubscribe = live.subscribe({
      onConnection(connected) { setOnline(connected); if (!connected) setRoundTyping(null) },
      onEvent(event) {
        const data = event.data as { active?: boolean; conversation?: unknown } | undefined
        if (event.topic === 'resync') {
          setRoundTyping(null)
          setTypingRevision(previous => previous + 1)
        }
        if (event.topic === 'round') {
          setRoundTyping(data?.active === true && identity === scopeId(data.conversation))
          if (identity === scopeId(data?.conversation)) updates.refresh()
        }
        if (event.topic === 'inbox' && identity === scopeId(data?.conversation)) {
          updates.refresh()
        }
        if (event.topic === 'timeline' || event.topic === 'resync') updates.refresh()
      },
    })
    return () => { unsubscribe(); updates.stop() }
  }, [client, identity, live])
  if (accessError) return null
  return <section className="inbox-activity" aria-label="Bot 活动">
    <header className="inbox-activity-head"><h3><ShellIcon name="callDetail" />调用详情</h3>
      <span className="inbox-activity-state" role="status"><i className="ui-anim-activity-blink" aria-hidden="true" />{activity.error || round.error ? '同步失败' : activity.isPending ? '同步中' : online ? '实时' : '实时连接已断开'}</span></header>
    {activity.isPending && <p role="status" className="ui-anim-shimmer-text">正在读取活动…</p>}
    {failureCount >= 3 && <p role="alert">实时读取失败。</p>}
    {activity.data && <RoundFlow records={activity.data.records} replyMonologues={activity.error ? undefined : activity.data.reply_monologues}
      idle={<div className="inbox-activity-idle"><span aria-hidden="true"><i className="ui-anim-activity-blink"/><i className="ui-anim-activity-blink"/><i className="ui-anim-activity-blink"/><i className="ui-anim-activity-blink"/></span>待机中<b className="ui-anim-activity-blink" aria-hidden="true"/></div>}
      live={sampleRound && round.data?.active ? round.data.round : null} />}
  </section>
}
