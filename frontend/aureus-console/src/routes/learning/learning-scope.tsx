import { useIsMutating, useMutation, useQueryClient, type UseQueryResult } from '@tanstack/react-query'
import { useId, useSyncExternalStore } from 'react'

import { ApiError } from '../../lib/api'
import { learningResourceKeys, queryKeys } from '../../lib/query'
import { Badge, Button, Card, Disclosure, Inline, NoticeSurface, ScrollEdge, Switch } from '../../ui'
import { learningError, saveSessionLearning, type LearningChat } from './api'

const narrowScope = '(max-width: 820px)'

function subscribeWidth(notify: () => void) {
  const media = matchMedia(narrowScope)
  media.addEventListener('change', notify)
  return () => media.removeEventListener('change', notify)
}

/** Keep the selected source visible when its directory collapses above mobile results. */
export function LearningScope({ label, chats, active, total, pending, select }: {
  label: string; chats: { id: string; chat: LearningChat; count?: number }[]
  active: string; total?: number; pending: boolean; select: (id: string) => void
}) {
  const narrow = useSyncExternalStore(subscribeWidth, () => matchMedia(narrowScope).matches, () => false)
  const current = chats.find(item => item.id === active)?.chat.chat_name || active || '全部聊天'
  const item = (id: string, name: string, description: string, count?: number) =>
    <button key={id} type="button" className="learning-scope-item" aria-current={active === id ? 'true' : undefined} onClick={() => select(id)}>
      <span className="learning-scope-copy"><strong>{name}</strong><small>{description}</small></span>
      <span className="learning-scope-count">{count ?? '—'}</span>
    </button>
  const directory = <ScrollEdge><nav className="learning-scope-list" aria-label={`${label}浏览范围`}>
    {item('', '全部聊天', '汇总所有来源', total)}
    {chats.map(({ id, chat, count }) => item(id, chat.chat_name || id,
      [chat.account_id, chat.is_legacy ? '历史来源' : ''].filter(Boolean).join(' · ') || '聊天来源', count))}
    {pending && <p className="learning-scope-empty">正在读取聊天…</p>}
  </nav></ScrollEdge>
  return <Card className="learning-scope-panel">
    {narrow ? <Disclosure summary={`浏览范围 · ${current}`}>{directory}</Disclosure>
      : <>
        <div className="learning-scope-heading"><strong>浏览范围</strong><span>{chats.length} 个会话</span></div>
        {directory}
      </>}
  </Card>
}

function SessionLearningSwitch({ scope, enabled }: { scope: string; enabled: boolean }) {
  const id = useId()
  const client = useQueryClient()
  const mutationKey = [...queryKeys.sessionSettings, scope, 'learning']
  const busy = useIsMutating({ mutationKey }) > 0
  const refresh = () => Promise.all([learningResourceKeys.expression, learningResourceKeys.jargon, queryKeys.sessionSettings]
    .map(queryKey => client.invalidateQueries({ queryKey })))
  const save = useMutation({
    mutationKey,
    mutationFn: (next: boolean) => saveSessionLearning(scope, next, enabled),
    onSuccess: refresh,
    onError: async error => { if (error instanceof ApiError && error.status === 409) await refresh() },
  })
  return <>
    <Inline gap="sm">
      <label className="ui-field-label" htmlFor={id}>允许学习表达与黑话</label>
      <Switch id={id} checked={enabled} disabled={busy} onChange={event => save.mutate(event.currentTarget.checked)} />
    </Inline>
    {save.isSuccess && save.data.learning_enabled === enabled && <Button type="button" size="sm"
      disabled={busy} onClick={() => save.mutate(!enabled)}>撤销学习授权变更</Button>}
    <span>关闭只停止从本会话学习新内容，已学条目仍可跨会话使用。</span>
    {save.error && <NoticeSurface tone="danger">{learningError(save.error)}</NoticeSurface>}
  </>
}

export function SessionLearning({ chat, directory }: {
  chat?: LearningChat; directory: Pick<UseQueryResult, 'error' | 'isFetching' | 'refetch'>
}) {
  // A failed refresh can leave an old permission in the cached directory.
  if (directory.error) return <NoticeSurface tone="danger"><Inline>
    {learningError(directory.error)}
    <Button size="sm" loading={directory.isFetching} onClick={() => void directory.refetch()}>重新读取会话</Button>
  </Inline></NoticeSurface>
  if (!chat) return null
  return <Inline gap="sm" justify="between">
    <Inline gap="sm">
      {chat.enable_learning != null && <Badge tone={chat.enable_learning ? 'ok' : chat.learning_enabled ? 'warn' : 'neutral'}>
        {chat.enable_learning ? '学习：开启' : chat.learning_enabled ? '已允许学习，当前来源受限' : '学习：关闭'}
      </Badge>}
      {chat.use_expression != null && <Badge tone={chat.use_expression ? 'ok' : 'neutral'}>全局召回：{chat.use_expression ? '开启' : '关闭'}</Badge>}
    </Inline>
    {chat.settings_scope && typeof chat.learning_enabled === 'boolean' &&
      <SessionLearningSwitch key={chat.settings_scope} scope={chat.settings_scope} enabled={chat.learning_enabled} />}
  </Inline>
}
