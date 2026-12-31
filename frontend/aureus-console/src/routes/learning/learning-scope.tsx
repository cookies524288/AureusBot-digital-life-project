import { useIsMutating, useMutation, useQueryClient, type UseQueryResult } from '@tanstack/react-query'
import { CollectionDirectory, CollectionNotice } from '../../ui/Collection'
import { DirectoryEntries } from '../../ui/editors'
import { ScrollEdge } from '../../ui/ScrollEdge'
import { OptionRow } from '../../ui/Editing'

import { ApiError } from '../../lib/api'
import { learningResourceKeys, queryKeys } from '../../lib/query'
import { LoadingDots, Badge, IconButton, Field, Inline, NoticeSurface, Select, Switch } from '../../ui'
import { learningError, learningSorts, saveSessionLearning, type LearningChat, type LearningSortOrder } from './api'

export function LearningSort({ value, onChange }: { value: LearningSortOrder; onChange: (order: LearningSortOrder) => void }) {
  return <Field label="排序">
    <Select value={value} title={value.startsWith('time') ? '缺少活动时间时按创建时间排序' : undefined}
      onChange={event => onChange(event.currentTarget.value as LearningSortOrder)}
      options={Object.entries(learningSorts).map(([value, label]) => ({ value, label }))} />
  </Field>
}

/** Keep the selected source visible when its directory collapses above mobile results. */
export function LearningScope({ label, chats, active, total, pending, select }: {
  label: string; chats: { id: string; chat: LearningChat; count?: number }[]
  active: string; total?: number; pending: boolean; select: (id: string) => void
}) {
  const current = chats.find(item => item.id === active)?.chat.chat_name || active || '全部聊天'
  const items = [
    { id: '', label: '全部聊天', count: total ?? '—' },
    ...chats.map(({ id, chat, count }) => ({
      id, label: chat.chat_name || id, subtitle: chat.account_id ?? undefined,
      count: count !== undefined && count > 99 ? '99+' : count ?? '—',
      note: chat.is_legacy && <Badge>历史来源</Badge>,
    })),
  ]
  return <CollectionDirectory title="浏览范围" selection={current} status={<Badge>{pending ? '—' : chats.length} 个会话</Badge>}>
    <ScrollEdge>
      <DirectoryEntries navigation label={`${label}浏览范围`} items={items} selected={active} onSelect={select}>
        {pending && <LoadingDots label="正在读取聊天…" />}
      </DirectoryEntries>
    </ScrollEdge>
  </CollectionDirectory>
}

function SessionLearningSwitch({ scope, enabled }: { scope: string; enabled: boolean }) {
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
    <OptionRow label="允许学习表达与黑话" description="关闭后，已学内容仍可跨会话使用。">
      <Switch checked={enabled} disabled={busy} onChange={event => save.mutate(event.currentTarget.checked)} />
    </OptionRow>
    {save.isSuccess && save.data.learning_enabled === enabled && <IconButton icon="undo" label="撤销学习授权变更" type="button" size="sm"
      disabled={busy} onClick={() => save.mutate(!enabled)} />}
    <CollectionNotice operation="学习授权" phase={save.error ? 'error' : busy ? 'pending' : 'idle'}
      message={save.error ? learningError(save.error) : undefined} />
  </>
}

export function SessionLearning({ chat, directory }: {
  chat?: LearningChat; directory: Pick<UseQueryResult, 'error' | 'isFetching' | 'refetch'>
}) {
  // A failed refresh can leave an old permission in the cached directory.
  if (directory.error) return <NoticeSurface tone="danger"><Inline>
    {learningError(directory.error)}
    <IconButton icon="refresh" label="重新读取会话" size="sm" loading={directory.isFetching} onClick={() => void directory.refetch()} />
  </Inline></NoticeSurface>
  if (!chat) return null
  return <Inline gap="sm">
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
