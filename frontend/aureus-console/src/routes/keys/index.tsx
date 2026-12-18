import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'

import { Button, IconButton, EmptyState, Inline, ListRow, NoticeSurface } from '../../ui'
import { getAuth } from '../../lib/auth'
import { queryKeys } from '../../lib/query'
import { runActiveRequest, useInitialReadWait } from '../../lib/wait'
import { KeyDialog, keyActions } from './key-dialog'
import { keyAccessDenied, keysKey, keysOptions, keysWriteKey, keyTypes, submitKey, type KeyAction } from './keys-data'
import { Icon } from '../../ui/icons/Icon'
import { PageHeader } from '../../ui/PageHeader'
import './keys.css'

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : '密钥请求失败。'
}

export default function KeysPage() {
  const client = useQueryClient()
  const { data: busy } = useQuery({ queryKey: keysWriteKey, enabled: false, queryFn: async () => false, initialData: false })
  const list = useQuery(keysOptions)
  const keys = keyAccessDenied(list.error) ? undefined : list.data
  useInitialReadWait(list.isFetching, keys !== undefined)
  const [active, setActive] = useState<KeyAction>()
  const [dialogError, setDialogError] = useState('')
  const [message, setMessage] = useState('')
  const [readError, setReadError] = useState('')
  const [restart, setRestart] = useState(false)
  const writable = keys !== undefined && keys.vault !== 'unreadable' && !busy && !readError && !list.isError
  const blocked = !keys || keys.vault === 'unreadable'

  useEffect(() => {
    if (blocked) setActive(undefined)
  }, [blocked])

  function open(action: KeyAction) {
    setDialogError('')
    setActive(action)
  }

  async function reread() {
    try {
      await client.fetchQuery({ ...keysOptions, staleTime: 0 })
      setReadError('')
    } catch (error) {
      setReadError(errorMessage(error))
    }
  }

  async function save(action: KeyAction, form: HTMLFormElement) {
    const session = getAuth()
    if (session.mode !== 'ready' || client.getQueryData(keysWriteKey)) return
    client.setQueryData(keysWriteKey, true)
    setDialogError('')
    setMessage('')
    try {
      await runActiveRequest(async () => {
        const receipt = await submitKey(action, form)
        if (getAuth() !== session) return
        setActive(undefined)
        setMessage(keyActions[action.type][2])
        setRestart(receipt.restart_required)
        await client.invalidateQueries({ queryKey: queryKeys.overview })
        await client.invalidateQueries({ queryKey: ['models'], refetchType: 'none' })
        await client.cancelQueries({ queryKey: keysKey, exact: true })
        if (getAuth() === session) await reread()
      }, 'save')
    } catch (error) {
      if (getAuth() === session) setDialogError(errorMessage(error))
    } finally {
      if (getAuth() === session) client.setQueryData(keysWriteKey, false)
    }
  }

  return <section className="key-page" aria-labelledby="keys-title">
    <PageHeader headingId="keys-title" title="密钥库" actions={<Button type="button" variant="primary" className="key-add" disabled={!writable}
      onClick={() => open({ type: 'create' })}><Icon name="plus" />添加密钥</Button>} />
    <p>这里仅显示名称和类型，不显示密钥原文。修改需要在本机操作并确认当前网页登录密码。</p>
    {list.isPending && <p role="status">正在读取密钥库…</p>}
    {(readError || list.error) && <NoticeSurface tone="danger" className="key-read-error">
      {readError && message ? `已收到操作回执，但重新读取失败：${readError}` : readError || errorMessage(list.error)}
      <Button type="button" disabled={busy || list.isFetching} onClick={() => void runActiveRequest(reread)}>重新读取</Button>
    </NoticeSurface>}
    {keys?.vault === 'unreadable' && <NoticeSurface tone="danger">密钥库无法解锁，请检查主密钥和容器文件。</NoticeSurface>}
    {keys && keys.vault !== 'unreadable' && !keys.entries.length && <EmptyState title="还没有密钥。" action={<Button disabled={!writable} onClick={() => open({ type: 'create' })}>添加第一个密钥</Button>} />}
    {keys && keys.entries.length > 0 && <ul className="key-list" aria-label="密钥列表">
      {keys.entries.map(entry => <ListRow className="key-entry" key={entry.id}>
        <div><h2>{entry.name}</h2><span>{keyTypes[entry.kind]}</span></div>
        <Inline className="key-actions" gap="xs" wrap={false}>
          <IconButton icon="rename" title="改名" label={`改名：${entry.name}`} disabled={!writable} onClick={() => open({ type: 'rename', entry })} />
          <IconButton icon="edit" title="修改密钥值" label={`修改密钥值：${entry.name}`} disabled={!writable} onClick={() => open({ type: 'update', entry })} />
          <IconButton icon="trash" title="删除" label={`删除：${entry.name}`} variant="danger" disabled={!writable} onClick={() => open({ type: 'remove', entry })} />
        </Inline>
      </ListRow>)}
    </ul>}
    {message && <p role="status">{message}{restart ? ' 重启程序后生效。' : ''}</p>}
    {active && !blocked && <KeyDialog action={active} busy={busy} error={dialogError}
      onClose={() => setActive(undefined)} onSubmit={form => void save(active, form)} />}
  </section>
}
