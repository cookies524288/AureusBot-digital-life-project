import { Button, IconButton, Inline } from '../../ui'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react'

import { ApiError } from '../../lib/api'
import { getAuth, updateBotPronoun } from '../../lib/auth'
import { queryKeys } from '../../lib/query'
import { runActiveRequest, useInitialReadWait } from '../../lib/wait'
import { baselineFields, baselineWrite, editBaseline, editField, finishReceipt, growthKeys, growthLayers, personaDraftKey,
  personaKey, personaWriteKey, readPersona, revokeOwner, writePersona, type BaselineFields, type Drafts, type EditTarget, type GrowthLayer } from './persona-data'
import { BaselineEditor, LayerEditor, LockEditor } from './persona-editors'
import '../console-pages.css'
import './persona.css'

interface Action {
  confirmation?: string
  undoLock?: Drafts['lockUndo']
  success: string
  target: EditTarget
  write: () => Promise<void>
}

function Confirmation({ action, close, submit }: { action: Action; close: () => void; submit: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => { dialog.current?.showModal() }, [])
  return <dialog closedby="any" className="ui-dialog persona-dialog" ref={dialog} aria-labelledby="persona-confirm-title" onCancel={close}>
    <h2 id="persona-confirm-title">确认修改</h2>
    <p>{action.confirmation}</p>
    <form method="dialog" className="persona-actions">
      <Button type="submit" autoFocus onClick={close}>取消</Button>
      <Button type="button" variant="primary" onClick={submit}>确认</Button>
    </form>
  </dialog>
}

function errorText(error: unknown) {
  return error instanceof Error ? error.message : '请求失败。'
}

const emptyDrafts: Drafts = {}

function usePersonaDrafts() {
  const client = useQueryClient()
  useEffect(() => { client.setQueryDefaults(personaDraftKey, { gcTime: Infinity }) }, [client])
  const subscribe = useCallback((onChange: () => void) => client.getQueryCache().subscribe(onChange), [client])
  // 受控输入需要在这次输入事件内读到草稿，避免延迟通知让 React 重写文本并移动光标。
  return useSyncExternalStore(subscribe, () => client.getQueryData<Drafts>(personaDraftKey) ?? emptyDrafts)
}

export default function PersonaPage() {
  const client = useQueryClient()
  const query = useQuery({ queryKey: personaKey, queryFn: ({ signal }) => readPersona(signal) })
  const drafts = usePersonaDrafts()
  const { data: busy } = useQuery({ queryKey: personaWriteKey, queryFn: () => false, enabled: false, initialData: false, gcTime: Infinity })
  const [confirmation, confirm] = useState<Action>()
  const [password, setPassword] = useState('')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const denied = query.error instanceof ApiError && (query.error.status === 403 || query.error.status === 401)
  const settings = denied ? undefined : query.data
  useInitialReadWait(query.isFetching, Boolean(settings))

  const change = (update: (previous: Drafts) => Drafts) => client.setQueryData<Drafts>(personaDraftKey, previous => update(previous ?? emptyDrafts))

  async function reread(session: ReturnType<typeof getAuth>) {
    const settings = await client.fetchQuery({ queryKey: personaKey, queryFn: ({ signal }) => readPersona(signal), staleTime: 0 })
    if (getAuth() === session) {
      updateBotPronoun(settings.bot_pronoun)
      change(finishReceipt)
    }
  }

  async function run(action?: Action) {
    const session = getAuth()
    if (client.getQueryData(personaWriteKey) || session.mode !== 'ready') return
    client.setQueryData(personaWriteKey, true)
    confirm(undefined)
    if (action?.target.section === 'baseline') setPassword('')
    setError('')
    setNotice('')
    let acknowledged = false
    try {
      await runActiveRequest(async () => {
        if (action) {
          await client.cancelQueries({ queryKey: personaKey, exact: true })
          if (getAuth() !== session) return
          await action.write()
          if (getAuth() !== session) return
          acknowledged = true
          void client.invalidateQueries({ queryKey: queryKeys.people })
          void client.invalidateQueries({ queryKey: queryKeys.monitor })
          change(previous => ({ ...previous, receipt: { target: action.target, message: action.success },
            lockUndo: action.target.section === 'locks' ? action.undoLock : previous.lockUndo }))
          setNotice(action.success)
          await client.cancelQueries({ queryKey: personaKey, exact: true })
          if (getAuth() !== session) return
        }
        await reread(session)
      }, action ? 'save' : 'read')
      if (!action && drafts.receipt && getAuth() === session) setNotice(drafts.receipt.message)
    } catch (failure) {
      if (getAuth() === session) setError((acknowledged || drafts.receipt ? '已收到保存回执，但重新读取失败：' : '') + errorText(failure))
    } finally {
      if (getAuth() === session) client.setQueryData(personaWriteKey, false)
    }
  }

  function request(action: Action) {
    if (action.confirmation) confirm(action)
    else void run(action)
  }

  function saveLock(layer: GrowthLayer, checked: boolean, operation: 'save' | 'restore' | 'undo' = 'save') {
    if (!settings) return
    const before = settings.locks[layer]
    change(previous => {
      const restoreLocks = previous.restoreLocks?.filter(item => item !== layer) ?? []
      if (operation === 'restore') restoreLocks.push(layer)
      return { ...previous, locks: { ...previous.locks, [layer]: checked }, restoreLocks }
    })
    request({
      success: operation === 'restore' ? '已恢复默认。' : operation === 'undo' ? '已撤销锁定修改。' : '锁定已保存。',
      target: { section: 'locks', layer }, undoLock: operation !== 'undo' && checked !== before ? { layer, before } : undefined,
      write: () => operation === 'restore' ? writePersona('/locks/restore-default', { layer, expected_locks: settings.locks })
        : writePersona('', { locks: { ...settings.locks, [layer]: checked }, expected_locks: settings.locks }),
    })
  }

  const original = settings && baselineFields(settings)
  const fields = original && { ...original, ...drafts.baseline }
  const locks = settings && { ...settings.locks, ...drafts.locks }
  const canEdit = !busy && !drafts.receipt
  const staleAccounts = drafts.accountBase && JSON.stringify(drafts.accountBase) !== JSON.stringify(settings?.layers.facts.user.accounts)
  return <section className="persona-page" aria-labelledby="persona-heading">
    <header className="console-page-header"><h1 id="persona-heading">人设</h1>
      {drafts.receipt || query.error
        ? <Button disabled={busy || query.isFetching} onClick={() => void run()}>重新读取人设</Button>
        : <IconButton icon="refresh" label="刷新人设" disabled={busy || query.isFetching} onClick={() => void run()} />}
    </header>
    {notice && <p className="console-page-banner" role="status">{notice}</p>}
    {drafts.receipt && !busy && !error && <p role="status">已收到保存回执，等待重新读取。</p>}
    {(error || query.error) && <p className="console-page-error" role="alert">{error || errorText(query.error)}</p>}
    {query.isPending && <p role="status">正在读取人设…</p>}
    {settings && original && fields && locks && <fieldset className="persona-editors" disabled={!canEdit}>
      {growthKeys.map(layer => {
        const value = drafts.text?.[layer] ?? settings.layers[layer]
        const title = growthLayers[layer]
        return <LayerEditor key={layer} layer={layer} value={value} changed={value !== settings.layers[layer]} history={settings.history[layer]}
          onChange={text => change(previous => ({ ...previous, text: editField(previous.text, layer, text, settings.layers) }))}
          onSave={() => request({ confirmation: `确定要保存「${title}」的修改吗？`, success: `${title}已保存，下一次回复就会用新的。`,
            target: { section: 'text', layer }, write: () => writePersona('', { text: { [layer]: value } }) })}
          onRollback={version => request({ confirmation: `确定要使用「${title}」的这个历史版本吗？`,
            success: `${title}已回退：所选内容存成了一个新版本。`, target: { section: 'text', layer },
            write: () => writePersona('/rollback', { layer, version_id: version.id }) })} />
      })}
      <LockEditor values={locks} drafts={drafts.locks} onChange={saveLock}
        onRestore={layer => saveLock(layer, false, 'restore')}
        onRetry={layer => saveLock(layer, locks[layer], drafts.restoreLocks?.includes(layer) ? 'restore' : 'save')}
        onDiscard={layer => change(previous => ({ ...previous, restoreLocks: previous.restoreLocks?.filter(item => item !== layer),
          locks: editField(previous.locks, layer, settings.locks[layer], settings.locks) }))}
        undo={drafts.lockUndo && settings.locks[drafts.lockUndo.layer] !== drafts.lockUndo.before ? drafts.lockUndo : undefined}
        onUndo={(layer, before) => saveLock(layer, before, 'undo')} />
      {staleAccounts &&
        <Inline><span role="alert">手动账号已在其他页面变更。</span>
          <Button type="button" onClick={() => change(previous => editBaseline(previous, 'accounts', original.accounts, original, settings.layers.facts.user.accounts))}>
            放弃账号草稿并读取最新列表
          </Button></Inline>}
      <BaselineEditor grants={settings.owner_grants} onRevoke={account => {
        try {
          const payload = revokeOwner(settings.layers.facts.user, account, password)
          request({ confirmation: '确认移除 ' + account.platform + ':' + account.id + ' 的全部主人授权和旧关联？立即生效，保留聊天历史。恢复时需重新授权。',
            success: '已移除该账号的主人授权和旧关联。', target: { section: 'baseline' }, write: () => writePersona('', payload) })
        } catch (failure) { setError(errorText(failure)) }
      }} fields={fields} originalGender={original.gender} pronoun={settings.bot_pronoun} password={password}
        changed={(Object.keys(fields) as (keyof BaselineFields)[]).some(key => fields[key] !== original[key])}
        onChange={(key, value) => change(previous => editBaseline(previous, key, value, original, settings.layers.facts.user.accounts))}
        onPassword={setPassword} onSave={event => {
          event.preventDefault()
          try {
            if (staleAccounts) {
              throw new Error('其他页面已修改手动账号。请先还原账号列表，再重新编辑。')
            }
            const payload = baselineWrite(fields, original, password)
            request({ confirmation: fields.accounts === original.accounts ? '确定要保存设定的修改吗？'
                : '确认将手动主人账号改为「' + (fields.accounts.trim() || '空') + '」？新增账号将立即获得主人权限。移除手动授权不会撤销独立的私聊验证。' , success: '设定已保存。', target: { section: 'baseline' },
              write: () => writePersona('', { ...payload, expected_accounts: drafts.accountBase ?? settings.layers.facts.user.accounts }) })
          } catch (failure) { setError(errorText(failure)) }
        }} />
    </fieldset>}
    {confirmation && <Confirmation action={confirmation} close={() => confirm(undefined)} submit={() => void run(confirmation)} />}
  </section>
}
