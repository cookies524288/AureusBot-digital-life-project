import { ThreadActivity } from '../../ui/threads'
import { useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'

import { apiData } from '../../lib/api'
import type { ConsoleLive } from '../../lib/console-live'
import { useReadAction } from '../../lib/wait'
import { LoadingDots, ActivityIdle, RegionFeedback, Text } from '../../ui'
import { liveRoundFailureThreshold, readLiveRound, watchReadFailures } from '../live-round-data'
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
  const [activityFailure, setActivityFailure] = useState<{ error: Error, count: number }>()
  const [roundFailure, setRoundFailure] = useState<{ error: Error, count: number }>()
  const scoped = new URLSearchParams({ conversation: JSON.stringify(entry.key) })
  const [activityKey, roundKey] = activityKeys(identity)
  const archivedPath = `/api/timeline?hours=1&limit=60&include_reply_monologues=true&${scoped}`
  const activity = useQuery({ queryKey: activityKey,
    queryFn: ({ signal }) => sample<TimelinePage & { background_images_running?: boolean }>(archivedPath, signal),
    refetchInterval: online ? false : 15_000 })
  const typingQuery = useQuery({ queryKey: ['inbox', 'typing', identity, typingRevision], enabled: !online || roundTyping === null,
    queryFn: ({ signal }) => sample<{ typing: boolean }>(`/api/inbox/typing?${conversationScope(entry.key)}`, signal),
    refetchInterval: online ? false : 1500, staleTime: 0, gcTime: 0 })
  const typing = roundTyping ?? (typingQuery.data?.typing === true)
  const sampleRound = typing || activity.data?.background_images_running === true
  const round = useQuery({ queryKey: roundKey, enabled: sampleRound, staleTime: 0,
    queryFn: ({ signal }) => readLiveRound(sampleSignal(signal), entry.key),
    refetchInterval: state => sampleRound && state.state.data?.active !== false && !isAccessDenied(state.state.error) ? 1000 : false })

  const accessError = activityAccessError(activity.error, round.error, typingQuery.error)
  useEffect(() => setTyping(!accessError && typing), [accessError, setTyping, typing])
  useEffect(() => {
    if (accessError) onDenied(accessError)
  }, [accessError, onDenied])
  useEffect(() => watchReadFailures(client, activityKeys(identity)[0], (error, count) => {
    setActivityFailure(error ? { error, count } : undefined)
  }), [client, identity])
  useEffect(() => {
    if (!sampleRound) {
      setRoundFailure(undefined)
      return
    }
    return watchReadFailures(client, activityKeys(identity)[1], (error, count) => {
      setRoundFailure(error ? { error, count } : undefined)
    })
  }, [client, identity, sampleRound])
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
  const archiveError = activityFailure?.error ?? activity.error
  const liveError = sampleRound ? roundFailure?.error ?? round.error : null
  const typingError = roundTyping === null ? typingQuery.error : null
  const failures = [
    { label: '活动记录', error: archiveError, retry: activity.refetch },
    { label: '实时调用', error: liveError, retry: round.refetch },
    { label: '输入状态', error: typingError, retry: typingQuery.refetch },
  ].filter(item => item.error)
  const retry = useReadAction('活动', failures.length > 0, options => failures.length
    ? Promise.all(failures.map(item => item.retry(options))) : activity.refetch(options))
  if (accessError) return null
  const repeated = Math.max(activityFailure?.count ?? 0, sampleRound ? roundFailure?.count ?? 0 : 0)
  const warning = repeated >= liveRoundFailureThreshold ? '实时读取失败' : '同步失败'
  const current = sampleRound && round.data?.active ? round.data.round : null
  const awaitingLive = sampleRound && !round.data && !activity.data?.records.length
  const pending = !current && (activity.isPending || awaitingLive)
  return <ThreadActivity label="Bot 活动" title={<><ShellIcon name="callDetail" />调用详情</>}
    status={online ? '实时' : '离线'} feedback={
      <RegionFeedback compact operation="活动" phase={failures.length ? activity.data || current ? 'stale' : 'error' : 'idle'}
        message={failures.length ? warning : undefined}
        detail={failures.map(item => item.label + '：' + item.error?.message).join('\n')}
        action={retry} />}>
    {pending && !failures.length && <LoadingDots label="正在读取活动…" />}
    {!awaitingLive && (activity.data || current) && <RoundFlow key={identity} records={activity.data?.records ?? []}
      replyMonologues={activity.data?.reply_monologues}
      idle={<ActivityIdle label="待机中" />}
      live={current} />}
  </ThreadActivity>
}
