import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'

import { apiData, jsonPost } from '../../../lib/api'
import { getAuth } from '../../../lib/auth'
import { runActiveRequest, useInitialReadWait } from '../../../lib/wait'
import { isAccessDenied, queryErrorMessage } from '../inbox-data'
import { challengeKey, configFields, configKey, configOptions, nestedChanges, parseConfigValue } from './config-data'
import type { ConfigData, ConfigField } from './config-data'
import { qqGroup, qqGroups } from './fields'
import './qq-settings.css'

const draftKey = ['inbox', 'qq-settings', 'draft'] as const
interface Draft { raw: Record<string, string | boolean>; values: Record<string, unknown>; errors: Record<string, string> }
const emptyDraft = (): Draft => ({ raw: {}, values: {}, errors: {} })
interface Challenge { command: string; expires_in: number }

function FieldControl({ field, raw, onChange }: {
  field: ConfigField; raw: string | boolean | undefined; onChange: (raw: string | boolean) => void
}) {
  const id = `qq-setting-${field.key}`
  const attributes = { id: field.readonly ? undefined : id, 'aria-label': field.title, 'aria-describedby': `${id}-hint`, disabled: field.readonly }
  if (field.schema.type === 'boolean') return <input {...attributes} type="checkbox"
    checked={typeof raw === 'boolean' ? raw : field.original === true} onChange={event => onChange(event.target.checked)} />
  const choices = field.schema.enum ?? (field.schema.const !== undefined ? [field.schema.const] : undefined)
  if (choices) return <select {...attributes} value={String(raw ?? field.original ?? '')} onChange={event => onChange(event.target.value)}>
    {choices.map(choice => <option key={choice} value={choice}>{choice}</option>)}
  </select>
  const numeric = field.schema.type === 'integer' || field.schema.type === 'number'
  return <input {...attributes} type={numeric ? 'number' : 'text'} step={field.schema.type === 'integer' ? 1 : 'any'}
    min={field.schema.minimum ?? field.schema.exclusiveMinimum} max={field.schema.maximum ?? field.schema.exclusiveMaximum}
    value={raw === undefined ? Array.isArray(field.original) ? field.original.join(', ') : String(field.original ?? '') : String(raw)}
    onChange={event => onChange(event.target.value)} />
}

export default function QQSettings({ onBack }: { onBack: () => void }) {
  const client = useQueryClient()
  const [draft, setDraft] = useState<Draft>(() => client.getQueryData(draftKey) ?? emptyDraft())
  const hasDraft = Object.keys(draft.raw).length > 0
  const query = useQuery({ ...configOptions, enabled: !hasDraft })
  const data = isAccessDenied(query.error) ? undefined : query.data
  useInitialReadWait(query.isFetching, data !== undefined)
  const status = useQuery({ queryKey: ['inbox', 'qq-settings', 'status'],
    queryFn: ({ signal }) => apiData<{ enabled: boolean; connected: boolean; last_error: string | null }>('/api/qq/status', { signal }) })
  const session = useQuery({ queryKey: ['inbox', 'qq-settings', 'session'],
    queryFn: ({ signal }) => apiData<{ qq_link?: boolean }>('/api/status', { signal }) })
  const challenge = useQuery<Challenge | null>({ queryKey: challengeKey, queryFn: () => null, enabled: false, staleTime: Infinity }).data
  const [busy, setBusy] = useState(false)
  const pending = useRef(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [search, setSearch] = useState('')
  const [restart, setRestart] = useState(false)
  const [restoreAll, setRestoreAll] = useState(false)
  const restoreDialog = useRef<HTMLDialogElement>(null)
  const password = useRef<HTMLInputElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => { heading.current?.focus() }, [])
  useEffect(() => {
    if (restoreAll) restoreDialog.current?.showModal()
  }, [restoreAll])
  const fields = data ? configFields(data) : []
  const terms = search.trim().toLowerCase().split(/\s+/).filter(Boolean)
  const matches = terms.length ? fields.filter(field => {
    const group = qqGroups.find(([key]) => key === qqGroup(field.key))!
    const text = `${field.title} ${field.hint} ${field.key} ${group[1]} ${group[2]}`.toLowerCase()
    return terms.every(term => text.includes(term))
  }) : []
  const count = Object.keys(draft.raw).length
  const invalid = Object.keys(draft.errors).length > 0
  const needsPassword = data?.password_sections.some(section => fields.some(field => field.section === section && !field.readonly))

  function updateDraft(next: Draft) { client.setQueryData(draftKey, next); setDraft(next) }
  function updateField(field: ConfigField, raw: string | boolean) {
    const parsed = parseConfigValue(field, raw)
    const next = { raw: { ...draft.raw }, values: { ...draft.values }, errors: { ...draft.errors } }
    delete next.values[field.key]
    delete next.errors[field.key]
    if (!parsed.error && JSON.stringify(parsed.value) === JSON.stringify(field.original)) delete next.raw[field.key]
    else {
      next.raw[field.key] = raw
      if (parsed.error) next.errors[field.key] = parsed.error
      else next.values[field.key] = parsed.value
    }
    updateDraft(next)
  }

  async function perform(action: () => Promise<void>) {
    if (pending.current) return
    pending.current = true
    setBusy(true)
    setError('')
    setMessage('')
    try { await runActiveRequest(action, 'save') }
    catch (failure) { setError(queryErrorMessage(failure)) }
    finally { pending.current = false; setBusy(false) }
  }

  function takePassword() {
    const result = password.current?.value || undefined
    if (password.current) password.current.value = ''
    return result
  }

  async function save() {
    if (!data || invalid || !Object.keys(draft.values).length) return
    const currentSession = getAuth()
    const result = await apiData<{ changed: string[]; restart_required: boolean }>('/api/config', {
      ...jsonPost({ changes: nestedChanges(draft.values), password: takePassword() }), method: 'PUT',
    })
    if (getAuth() !== currentSession) return
    const config = { ...data.config }
    for (const [section, changes] of Object.entries(nestedChanges(draft.values))) config[section] = { ...config[section], ...changes }
    client.setQueryData(configKey, { ...data, config })
    updateDraft(emptyDraft())
    setRestart(result.restart_required)
    setMessage(`配置已保存（改了 ${result.changed.length} 项），重启后生效。`)
  }

  async function restoreField(field: ConfigField) {
    if (!data) return
    const currentSession = getAuth()
    const result = await apiData<{ value: unknown; changed: boolean; restart_required: boolean }>('/api/config/restore-default',
      jsonPost({ field: field.key, password: takePassword() }))
    if (getAuth() !== currentSession) return
    client.setQueryData(configKey, { ...data, config: { ...data.config,
      [field.section]: { ...data.config[field.section], [field.field]: result.value } } })
    const next = { raw: { ...draft.raw }, values: { ...draft.values }, errors: { ...draft.errors } }
    delete next.raw[field.key]; delete next.values[field.key]; delete next.errors[field.key]
    updateDraft(next)
    setRestart(result.restart_required)
    setMessage(result.changed ? '已恢复默认，重启后生效。' : '已使用默认值。')
  }

  async function confirmRestore(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const confirmedPassword = new FormData(form).get('password')
    if (typeof confirmedPassword !== 'string' || !confirmedPassword) return
    form.reset()
    await perform(async () => {
      const currentSession = getAuth()
      const result = await apiData<{ config: ConfigData['config']; changed: string[]; restart_required: boolean }>(
        '/api/config/restore-defaults', jsonPost({ password: confirmedPassword }))
      if (getAuth() !== currentSession || !data) return
      client.setQueryData(configKey, { ...data, config: result.config })
      updateDraft(emptyDraft())
      document.documentElement.dataset.font = 'pixel'
      try { localStorage.removeItem('aureus-font') } catch {}
      setRestart(result.restart_required)
      setMessage(result.changed.length ? '已恢复全部可恢复运行设置，重启后生效。' : '已恢复默认设置。')
      restoreDialog.current?.close()
      setRestoreAll(false)
    })
  }

  function discard() {
    if (window.confirm('放弃所有没保存的改动？')) { updateDraft(emptyDraft()); setMessage('已放弃未保存的修改。') }
  }

  async function linkAccount(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const accountId = new FormData(event.currentTarget).get('account_id')
    await perform(async () => {
      const currentSession = getAuth()
      const result = await apiData<Challenge>('/api/qq-link', jsonPost({ account_id: accountId }))
      if (getAuth() === currentSession) client.setQueryData(challengeKey, result)
    })
  }

  async function finishLink(confirm: boolean) {
    const currentSession = getAuth()
    const result = confirm
      ? await apiData<{ account_id: string }>('/api/qq-link/confirm', { method: 'POST' })
      : await apiData<{ ok: boolean }>('/api/qq-link', { method: 'DELETE' })
    if (getAuth() !== currentSession) return
    client.setQueryData(challengeKey, null)
    setMessage('account_id' in result ? `已绑定 QQ 账号 ${result.account_id}` : '验证码已撤销。')
  }

  return <section className="inbox-qq-settings" aria-labelledby="inbox-qq-settings-title">
    <header><h1 id="inbox-qq-settings-title" tabIndex={-1} ref={heading}>QQ 设置</h1>
      <button type="button" onClick={onBack} disabled={busy}>返回平台桌面</button></header>
    <p>连接、会话范围、聊天动作、表情与聊天工具。</p>
    {query.isPending && <p role="status">正在读取设置…</p>}
    {query.error && <div role="alert">{queryErrorMessage(query.error)} <button type="button" onClick={() => void runActiveRequest(() => query.refetch())}>重试读取设置</button></div>}
    {data && <>
      {!data.exists && <p role="status">配置文件尚未生成；下列为服务端当前生效的配置默认值。</p>}
      <div className="qq-settings-toolbar"><button type="button" disabled={busy} onClick={() => void perform(async () => {
        await apiData('/api/open-config-folder', { method: 'POST' }); setMessage('已打开配置文件夹。')
      })}>打开配置文件夹</button>
        <button type="button" disabled={busy} onClick={() => { setError(''); setRestoreAll(true) }}>恢复全部默认设置</button></div>
      <label className="qq-settings-search">搜索 QQ 设置<input type="search" value={search} onChange={event => setSearch(event.target.value)} /></label>
      {terms.length > 0 && <div className="qq-settings-results" aria-label="设置搜索结果">
        <p role="status">{matches.length ? `找到 ${matches.length} 项设置。` : '没有匹配的设置，可清空搜索返回。'}</p>
        {matches.map(field => <button type="button" key={field.key} onClick={() => {
          const target = document.getElementById(`qq-setting-${field.key}`)
          target?.scrollIntoView({ block: 'center' }); target?.focus({ preventScroll: true })
        }}>{field.title} · {qqGroups.find(([key]) => key === qqGroup(field.key))![1]}</button>)}
        <button type="button" onClick={() => setSearch('')}>清空搜索</button>
      </div>}
      <section className="qq-settings-status" aria-label="QQ 通道状态"><h2>通道状态</h2>
        <p>配置开关：{data.config.qq?.enabled ? '已开启' : '未开启'} · 连接状态：{status.data && !status.error
          ? status.data.connected ? '已连接' : status.data.enabled ? '未连接' : '未开启' : '未提供实时信息'}</p>
        <p>机器人账号：{data.config.qq?.account_id ? `••••${String(data.config.qq.account_id).slice(-4)}` : '未配置'} · 配置允许群：
          {data.config.qq?.allowed_group_id ? `••••${String(data.config.qq.allowed_group_id).slice(-4)}` : '未限定群号'}</p>
        {status.data?.last_error && !status.error && <p>最近错误：{status.data.last_error}</p>}
        {status.error && <p role="alert">{queryErrorMessage(status.error)}</p>}
      </section>
      <fieldset disabled={busy} className="qq-settings-fields"><legend className="console-sr-only">QQ 配置字段</legend>
        {qqGroups.map(([group, title, description]) => <section key={group} className="qq-settings-group" aria-label={title}>
          <h2>{title}</h2><p>{description}</p>
          <div className="qq-settings-grid">{fields.filter(field => qqGroup(field.key) === group).map(field => <div key={field.key} className="qq-setting-row">
            <div><label htmlFor={`qq-setting-${field.key}`}>{field.title}</label><small>{field.readonly ? '只读' : '重启后生效'}</small>
              <p id={`qq-setting-${field.key}-hint`}>{field.hint}</p><code>{field.key}</code></div>
            <div className="qq-setting-control">{field.key === 'heartbeat.chat_meme_glossary'
              ? <p id={`qq-setting-${field.key}`} tabIndex={-1}>自定义 {data.chat_meme_glossary_count ?? '条数未知'} 条 · 在数据目录的 config/aureus.toml 中编辑</p>
              : field.readonly ? <div id={`qq-setting-${field.key}`} tabIndex={-1}><FieldControl field={field} raw={undefined} onChange={() => undefined} /></div>
              : <FieldControl field={field} raw={draft.raw[field.key]} onChange={raw => updateField(field, raw)} />}
              {draft.errors[field.key] && <p role="alert">{draft.errors[field.key]}</p>}
              {field.canRestore && <button type="button" aria-label={`恢复${field.title}默认值`} onClick={() => void perform(() => restoreField(field))}>恢复默认</button>}
            </div></div>)}</div>
          {group === 'connection' && <section className="qq-settings-link" aria-label="QQ 账号关联">
            <h3>QQ 账号关联</h3>
            {session.error && <p role="alert">{queryErrorMessage(session.error)}</p>}
            {session.data?.qq_link && !session.error ? <>
              <p>绑定本人的 QQ 账号。在网页生成验证码后，到 QQ 私聊本助手并发送验证命令。</p>
              <form onSubmit={event => void linkAccount(event)}><label>本人的 QQ 号<input name="account_id" inputMode="numeric" pattern="[1-9][0-9]{0,19}" required /></label>
                <button type="submit">生成验证码</button></form>
              {challenge && <div><label>到 QQ 私聊发送的验证命令<input readOnly value={challenge.command} /></label>
                <p>验证码有效期 {challenge.expires_in} 秒（通常为 5 分钟）。到 QQ 私聊发送后，再回网页确认。</p>
                <button type="button" onClick={() => void perform(() => finishLink(true))}>确认已发送</button>
                <button type="button" onClick={() => void perform(() => finishLink(false))}>撤销验证码</button></div>}
            </> : !session.isPending && !session.error && <p>当前会话未开放 QQ 账号关联。</p>}
          </section>}
        </section>)}
      </fieldset>
      <footer className="qq-settings-save"><span role="status">未保存 {count} 项</span>
        {needsPassword && <label>当前网页密码<input type="password" ref={password} autoComplete="current-password" /></label>}
        <button type="button" disabled={busy || !count} onClick={discard}>放弃修改</button>
        <button type="button" disabled={busy || invalid || !Object.keys(draft.values).length} onClick={() => void perform(save)}>保存设置</button></footer>
    </>}
    {restart && <p role="status">配置已写入；重启程序后生效。</p>}
    {message && <p role="status">{message}</p>}
    {!restoreAll && error && <p role="alert">{error}</p>}
    {restoreAll && <dialog ref={restoreDialog} aria-labelledby="qq-restore-title" aria-describedby="qq-restore-scope"
      onCancel={event => { if (busy) event.preventDefault() }} onClose={() => setRestoreAll(false)}>
      <h2 id="qq-restore-title">恢复全部默认设置</h2><div id="qq-restore-scope">
        <p>全部已保存的可恢复运行设置将恢复为默认值，重启后生效；此浏览器的界面字体会立即恢复默认，未保存的修改会丢弃。范围不限于 QQ。</p>
        <p>只读项、没有默认值的设置、账户凭据和绑定、人设、密钥、模型及其它页面的配置和数据均保留。</p></div>
      <form onSubmit={event => void confirmRestore(event)}><label>当前密码<input name="password" type="password" autoComplete="current-password" required disabled={busy} /></label>
        {error && <p role="alert">{error}</p>}
        <div><button type="button" disabled={busy} autoFocus onClick={() => { restoreDialog.current?.close(); setRestoreAll(false) }}>取消</button>
          <button type="submit" disabled={busy}>确认恢复全部默认</button></div></form>
    </dialog>}
  </section>
}
