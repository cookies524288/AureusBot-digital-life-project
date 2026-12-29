import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'

import { LoadingDots, Badge, CardHeading, EmptyState, IconButton, Inline, ListRow, RegionFeedback, ResourcePage } from '../../ui'
import { getAuth } from '../../lib/auth'
import { queryKeys } from '../../lib/query'
import { runActiveRequest } from '../../lib/wait'
import { KeyDialog, keyActions } from './key-dialog'
import { keyAccessDenied, keyActivationMessage, keysKey, keysOptions, keysWriteKey, keyTypes,
  keyWriteUncertain, submitKey, type KeyAction } from './keys-data'

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : '密钥请求失败。'
}

export default function KeysPage() {
  const client = useQueryClient()
  const { data: busy } = useQuery({ queryKey: keysWriteKey, enabled: false, queryFn: async () => false, initialData: false })
  const list = useQuery(keysOptions)
  const keys = keyAccessDenied(list.error) ? undefined : list.data
  const [active, setActive] = useState<KeyAction>()
  const [dialogError, setDialogError] = useState('')
  const [receipt, setReceipt] = useState<{ result: string; effect: string; awaitingRead: boolean }>()
  const [uncertain, setUncertain] = useState<'waiting' | 'checked'>()
  const add = useRef<HTMLButtonElement>(null)
  const retry = useRef<HTMLButtonElement>(null)
  const rows = useRef(new Map<string, HTMLButtonElement>())
  const opener = useRef<HTMLButtonElement>(null)
  const restore = useRef<{ removedAt?: number }>(null)
  const blocked = !keys || keys.vault === 'unreadable'
  const checkingWrite = uncertain === 'waiting' || (uncertain === 'checked' && Boolean(active))
  const writable = !blocked && !busy && !list.isError && !checkingWrite

  useEffect(() => {
    if (blocked) {
      setActive(undefined)
      setReceipt(undefined)
      setDialogError('')
      setUncertain(undefined)
    }
  }, [blocked])

  useEffect(() => {
    if (!busy && list.isSuccess && receipt?.awaitingRead) setReceipt({ ...receipt, awaitingRead: false })
  }, [busy, list.isSuccess, receipt])

  // The dialog unmounts when the write succeeds. Controls stay disabled until the read completes.
  useLayoutEffect(() => {
    if (busy || active || !restore.current) return
    const { removedAt } = restore.current
    restore.current = null
    if (document.activeElement !== document.body) return
    if (!writable) {
      retry.current?.focus()
      return
    }
    const entries = keys.entries
    const adjacent = removedAt !== undefined && entries[Math.min(removedAt, entries.length - 1)]
    const target = adjacent ? rows.current.get(adjacent.id) : opener.current
    if (target?.isConnected) target.focus()
    else add.current?.focus()
  }, [active, busy, keys, writable])

  function open(action: KeyAction, trigger: HTMLButtonElement) {
    if (!writable) return
    opener.current = trigger
    setDialogError('')
    setUncertain(undefined)
    setActive(action)
  }

  async function reread() {
    const result = await list.refetch({ cancelRefetch: false })
    if (uncertain && result.isSuccess) setUncertain(current => current === 'waiting' ? 'checked' : current)
  }

  async function save(action: KeyAction, form: HTMLFormElement) {
    const session = getAuth()
    if (!writable || session.mode !== 'ready' || client.getQueryData(keysWriteKey)) return
    client.setQueryData(keysWriteKey, true)
    setDialogError('')
    setReceipt(undefined)
    try {
      await runActiveRequest(async () => {
        const receipt = await submitKey(action, form)
        if (getAuth() !== session) return
        restore.current = { removedAt: action.type === 'remove'
          ? keys?.entries.findIndex(entry => entry.id === action.entry.id) : undefined }
        setActive(undefined)
        setReceipt({ result: keyActions[action.type][2], effect: keyActivationMessage(receipt), awaitingRead: true })
        await client.invalidateQueries({ queryKey: queryKeys.overview })
        await client.invalidateQueries({ queryKey: ['models'], refetchType: 'none' })
        await client.cancelQueries({ queryKey: keysKey, exact: true })
        if (getAuth() === session) await reread()
      }, 'save')
    } catch (error) {
      if (getAuth() !== session) return
      if (keyWriteUncertain(error)) setUncertain('waiting')
      else setDialogError(errorMessage(error))
    } finally {
      if (getAuth() === session) client.setQueryData(keysWriteKey, false)
    }
  }

  const retryRead = () => void runActiveRequest(reread)
  const retryNeeded = list.isError || keys?.vault === 'unreadable' || checkingWrite
  const question = list.isError ? '写入结果未确认，列表刷新失败'
    : uncertain === 'waiting' ? '写入结果未确认，请重新读取'
      : active ? '结果未确认，关闭后核对列表' : '写入结果未确认，请核对列表'
  const readFailure = list.error ? errorMessage(list.error) : undefined
  const stale = receipt?.awaitingRead ? '已保存，列表刷新失败' : '列表刷新失败，显示上次结果'
  const message = list.isPending ? undefined
    : keys?.vault === 'unreadable' ? '密钥库无法解锁，请检查主密钥和容器文件。'
      : uncertain && keys ? question
        : list.isError ? keys ? stale + (receipt?.effect ?? '') : readFailure
          : receipt ? receipt.result + receipt.effect : keys?.entries.length ? `共 ${keys.entries.length} 项` : undefined
  const phase = list.isPending ? 'pending' : blocked ? 'error' : list.isError ? 'stale'
    : uncertain ? 'uncertain' : receipt ? 'success' : 'idle'

  return <ResourcePage headingId="keys-title" title="密钥库"
    actions={<IconButton icon="plus" label="添加密钥" ref={add} variant="primary" disabled={blocked || busy} aria-disabled={!writable}
      onClick={event => open({ type: 'create' }, event.currentTarget)} />}
    feedback={<RegionFeedback operation="密钥列表状态" phase={phase} message={active && !blocked ? undefined : message}
      detail={keys && !active ? readFailure : undefined}
      action={{ ref: retry, label: retryNeeded ? '重新读取' : '刷新列表', icon: 'refresh',
        onClick: retryRead, pending: busy || list.isFetching }} />}
    empty={list.isPending ? <LoadingDots label="正在读取密钥库…" /> : !blocked && !receipt?.awaitingRead && !checkingWrite && !keys.entries.length && <EmptyState title="还没有密钥。" />}
    listLabel={keys?.entries.length ? '密钥列表' : undefined}
    list={keys?.entries.map(entry => <ListRow key={entry.id}>
      <CardHeading level={2} title={entry.name} status={<Badge>{keyTypes[entry.kind]}</Badge>} actions={<Inline gap="xs" wrap={false}>
        <IconButton icon="rename" title="改名" label={`改名：${entry.name}`} disabled={busy} aria-disabled={!writable}
          ref={button => { if (button) rows.current.set(entry.id, button); else rows.current.delete(entry.id) }}
          onClick={event => open({ type: 'rename', entry }, event.currentTarget)} />
        <IconButton icon="edit" title="修改密钥值" label={`修改密钥值：${entry.name}`} disabled={busy} aria-disabled={!writable}
          onClick={event => open({ type: 'update', entry }, event.currentTarget)} />
        <IconButton icon="trash" title="删除" label={`删除：${entry.name}`} variant="danger" disabled={busy} aria-disabled={!writable}
          onClick={event => open({ type: 'remove', entry }, event.currentTarget)} />
      </Inline>} />
    </ListRow>)}
    dialogs={active && !blocked && <KeyDialog action={active} busy={busy} error={dialogError}
      submitDisabled={!busy && !writable}
      feedback={<RegionFeedback compact operation="编辑列表状态" phase={uncertain ? 'uncertain' : readFailure ? 'stale' : 'idle'}
        message={uncertain ? question : readFailure ? '列表刷新失败' : undefined}
        detail={readFailure}
        action={{ label: retryNeeded ? '重新读取' : '刷新密钥列表', icon: retryNeeded ? undefined : 'refresh',
          onClick: retryRead, pending: list.isFetching || busy }} />}
      onClose={() => setActive(undefined)} onSubmit={form => void save(active, form)} />} />
}
