import { EditForm } from '../../ui/Editing'
import { DecisionButton, IconButton, Dialog, Disclosure, Facts, Field, Input, Stack, Text } from '../../ui'
import { useEffect, useId, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { useQuery } from '@tanstack/react-query'

import { apiData, ApiError, jsonPost } from '../../lib/api'
import { runActiveRequest } from '../../lib/wait'
import { conversationId, conversationScope, entryMatches, queryErrorMessage } from './inbox-data'
import type { Conversation, ConversationKey } from './inbox-data'

interface Preview {
  id: string; cutoff: string; conversation: ConversationKey; expires_at: string
  originals: number; timeline_only: number; image_vectors: number
  read_water: number; inbox_water: number; timeline_water: number
}

export function InboxRetention({ entry, refreshThread }: { entry: Conversation; refreshThread: () => Promise<void> }) {
  const path = `/api/inbox/history-cleanup?${conversationScope(entry.key)}`
  const query = useQuery({ queryKey: ['inbox', 'retention', conversationId(entry)], staleTime: 0,
    queryFn: ({ signal }) => apiData<{ preview: Preview | null }>(path, { signal }) })
  const preview = !query.error && entryMatches(entry, query.data?.preview?.conversation) ? query.data?.preview : null
  const formId = useId()
  const [reviewing, setReviewing] = useState<string>()
  const current = preview && reviewing === preview.id
  const [pending, setPending] = useState(false)
  const [status, setStatus] = useState('')
  const [blocked, setBlocked] = useState<string>()
  const canConfirm = preview && preview.originals + preview.timeline_only > 0 && blocked !== preview.id
  const mounted = useRef(false)
  const submission = useRef(false)
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])
  // Require a fresh review if the proposal changes while the dialog is open.
  useEffect(() => { setReviewing(undefined) }, [preview?.id])

  async function confirm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!preview || !current || !canConfirm || submission.current) return
    const form = event.currentTarget
    const password = new FormData(form).get('password')
    if (typeof password !== 'string' || !password) return
    submission.current = true
    setPending(true)
    setStatus('正在复核并清理…')
    try {
      const result = await runActiveRequest(() => apiData<{ completed: true }>(path, jsonPost({ proposal_id: preview.id, password })), 'save')
      if (!mounted.current) return
      if (result.completed !== true) throw new Error('服务未确认历史清理结果。')
      form.reset()
      setReviewing(undefined)
      setBlocked(preview.id)
      setStatus('已按确认范围清理。未读、新到消息和其他会话未更改。')
      await Promise.all([refreshThread(), query.refetch()])
    } catch (error) {
      if (!mounted.current) return
      if (error instanceof ApiError && error.status === 409) {
        setReviewing(undefined)
        setBlocked(preview.id)
        void query.refetch()
      }
      setStatus(queryErrorMessage(error))
    } finally { submission.current = false; if (mounted.current) setPending(false) }
  }

  if (!preview && !status && !query.error) return null
  return <Stack role="region" gap="xs" aria-label="旧历史清理">
    {query.error && <Text role="alert">{queryErrorMessage(query.error)}</Text>}
    {preview && blocked !== preview.id && <IconButton icon="info" label="查看旧历史清理提议" variant="ghost" size="sm" aria-haspopup="dialog"
      disabled={pending}
      onClick={() => { setStatus(''); setReviewing(preview.id) }} />}
    {!current && status && <Text role="status">{status}</Text>}
    {preview && current && <Dialog open title="助手提出的旧历史清理" dismissible={!pending}
      onOpenChange={() => setReviewing(undefined)} actions={<>
        <DecisionButton choice="cancel" disabled={pending} onClick={() => setReviewing(undefined)} />
        {canConfirm && <DecisionButton choice="confirm" label="确认清理本地旧历史" form={formId} variant="danger" type="submit" loading={pending} />}
      </>}>
      <Stack>
        <Facts items={[
          { label: 'QQ 账号', value: entry.key.account_id },
          { label: entry.key.kind === 'group' ? '群' : '私聊', value: entry.key.recipient_id },
          { label: '临时群', value: entry.key.temporary_group_id },
          { label: '清理范围', value: preview.cutoff.slice(0, 10) + ' 之前（不含当天）' },
        ]} />
        <Text>永久删除 {preview.originals} 条本地收发原件</Text>
        <Text>从图片搜索移除 {preview.image_vectors} 项关联图片</Text>
        <Text>仅在本会话隐藏 {preview.timeline_only} 条旧时间线记录。</Text>
        <Text>保留时间线、迁入备份、其他记忆和仍在使用的媒体。不会撤回 QQ 消息。</Text>
        <Text>未读、新到和收录日期不明的记录不会清理。</Text>
        <Disclosure summary="查看本次清理的技术范围">
          <Facts items={[
            { label: '会话已读水位', value: preview.read_water },
            { label: '原件水位', value: preview.inbox_water },
            { label: '旧来源水位', value: preview.timeline_water },
          ]} />
        </Disclosure>
        {canConfirm ? <EditForm id={formId} onSubmit={event => void confirm(event)}>
          <Field label="确认清理的当前网页密码">
            <Input name="password" type="password" autoComplete="current-password" required disabled={pending} maxLength={256} />
          </Field>
        </EditForm> : <Text>没有符合范围的历史，不需要确认。</Text>}
        {status && <Text role="status">{status}</Text>}
      </Stack>
    </Dialog>}
  </Stack>
}
