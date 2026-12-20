import { Badge, Button, Inline, Input, ScrollEdge, Select, Stack, Textarea, Switch } from '../../ui'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent, KeyboardEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'

import { apiData, jsonPost } from '../../lib/api'
import { typedGet, typedPost, typedPut } from '../../lib/typed-api'
import { getAuth, requestPasswordChange } from '../../lib/auth'
import { queryKeys, platformStatusRefresh, platformStatusSignal } from '../../lib/query'
import { focusAfterRouteEntrance } from '../../lib/route-focus'
import { runActiveRequest, useInitialReadWait } from '../../lib/wait'
import { applyFont, currentFont } from '../../lib/font'
import { ThemeToggle } from '../../Shell'
import { ConfirmDialog } from '../../ui/ConfirmDialog'
import { accessDenied, challengeKey, changeConfigValue, configDependencyReason, configDisplayValue, configError, configReceipt, configFieldEffect, configFields, configGroups, configKey, configOptions, configSection, fontField, nestedChanges, parseConfigValue, searchConfig, visibleConfigTabs } from './config-data'
import type { ConfigData, ConfigField } from './config-data'
import { configSectionGroups } from './fields'
import { AppearancePanel } from './AppearancePanel'
import './settings.css'

const draftRoot = ['config', 'draft'] as const
const globalDraft = [...draftRoot, 'global'] as const
const qqDraft = [...draftRoot, 'qq'] as const
const fieldId = (key: string) => `config-setting-${key}`
interface Draft { raw: Record<string, string | boolean>; values: Record<string, unknown>; errors: Record<string, string> }
const emptyDraft = (): Draft => ({ raw: {}, values: {}, errors: {} })
interface Challenge { command: string; expires_in: number }

export function FieldControl({ field, raw, onChange, isQQ, error, dependencyReason }: {
  field: ConfigField; raw: string | boolean | undefined; onChange: (raw: string | boolean) => void
  isQQ: boolean; error?: string; dependencyReason?: string
}) {
  const id = fieldId(field.key)
  const attributes = { id: field.readonly ? undefined : id, 'aria-label': field.title,
    'aria-describedby': [isQQ ? `${id}-help` : `${id}-hint`, error && `${id}-error`,
      dependencyReason && `${id}-dependency`].filter(Boolean).join(' '),
    'aria-invalid': error ? true : undefined, disabled: field.readonly || Boolean(dependencyReason) }
  if (field.schema.type === 'boolean') {
    return (
      <Switch
        {...attributes}
        checked={typeof raw === 'boolean' ? raw : field.original === true}
        onChange={event => onChange(event.target.checked)}
      />
    )
  }
  const choices = field.schema.enum ?? (field.schema.const !== undefined ? [field.schema.const] : undefined)
  if (choices) return <Select {...attributes} value={String(raw ?? field.original ?? '')} onChange={event => onChange(event.target.value)}>
    {choices.map(choice => <option key={choice} value={choice}>{field.choiceLabels?.[choice] ?? choice}</option>)}
  </Select>
  if (['array', 'object'].includes(field.schema.type ?? '') && field.key !== 'heartbeat.qq_reaction_allowed_ids') {
    return <Textarea {...attributes} rows={4} value={String(raw ?? JSON.stringify(field.original ?? [], null, 2))}
      onChange={event => onChange(event.target.value)} />
  }
  const numeric = field.schema.type === 'integer' || field.schema.type === 'number'
  return <Input {...attributes} type={numeric ? 'number' : 'text'} step={field.schema.type === 'integer' ? 1 : 'any'}
    min={field.schema.minimum ?? field.schema.exclusiveMinimum} max={field.schema.maximum ?? field.schema.exclusiveMaximum}
    value={raw === undefined ? Array.isArray(field.original) ? field.original.join(', ') : String(field.original ?? '') : String(raw)}
    onChange={event => onChange(event.target.value)} />
}

export default function RuntimeSettings({ onBack, focusField }: { onBack?: () => void; focusField?: string }) {
  const full = onBack === undefined
  const draftKey = full ? globalDraft : qqDraft
  const client = useQueryClient()
  const [draft, setDraft] = useState<Draft>(() => client.getQueryData(draftKey) ?? emptyDraft())
  const hasDraft = Object.keys(draft.raw).length > 0
  const query = useQuery({ ...configOptions, enabled: !hasDraft || !client.getQueryData(configKey) })
  const denied = accessDenied(query.error)
  const data = denied ? undefined : query.data
  useEffect(() => {
    if (!denied) return
    client.removeQueries({ queryKey: draftRoot })
    setDraft(emptyDraft())
  }, [client, denied])
  useInitialReadWait(query.isFetching, data !== undefined)
  const [selected, setSelected] = useState(full ? '' : 'qq')
  const [located, setLocated] = useState<string>()
  const appliedFocus = useRef<string>(undefined)
  const [font, setFont] = useState(currentFont)
  const status = useQuery({ ...platformStatusRefresh, queryKey: queryKeys.qqStatus, enabled: selected === 'qq' && !!data,
    queryFn: ({ signal }) => apiData<{ available?: boolean; enabled: boolean; connected: boolean; last_error: string | null }>('/api/qq/status', { signal: platformStatusSignal(signal) }) })
  const session = useQuery({ queryKey: ['config', 'qq-session'], enabled: selected === 'qq' && !!data,
    queryFn: ({ signal }) => typedGet('/api/status', { signal }) })
  const challenge = useQuery<Challenge | null>({ queryKey: challengeKey, queryFn: () => null, enabled: false, staleTime: Infinity }).data
  const [busy, setBusy] = useState(false)
  const pending = useRef(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [search, setSearch] = useState('')
  const pendingCount = Object.keys(data?.pending_runtime ?? {}).length
  const [restoreAll, setRestoreAll] = useState(false)
  const [restoreTarget, setRestoreTarget] = useState<ConfigField>()
  const [discardConfirm, setDiscardConfirm] = useState(false)
  const restoreDialog = useRef<HTMLDialogElement>(null)
  const password = useRef<HTMLInputElement>(null)
  const resetPassword = useRef<HTMLInputElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const searchInput = useRef<HTMLInputElement>(null)
  const results = useRef<HTMLDivElement>(null)
  const tabList = useRef<HTMLElement>(null)
  useEffect(() => {
    if (heading.current) return focusAfterRouteEntrance(heading.current)
  }, [])
  useEffect(() => {
    if (restoreAll) restoreDialog.current?.showModal()
  }, [restoreAll])
  useEffect(() => {
    if (!located) return
    const target = document.getElementById(fieldId(located))
    if (!target) {
      setLocated(undefined)
      return
    }
    return focusAfterRouteEntrance(target, element => {
      element.closest('.qq-setting-row')?.scrollIntoView({ block: 'center', inline: 'nearest' })
      element.focus({ preventScroll: true })
      setLocated(undefined)
    })
  }, [located, selected])
  // 窄屏分区导航横向滚动；深链或保存后让当前分区保持可见（旧壳 focusConfigSection 同样会带入视野）。
  useEffect(() => {
    tabList.current?.querySelector<HTMLElement>('[aria-current="true"]')
      ?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }, [selected, full, data])
  const fields = useMemo(() => (data ? configFields(data, full, !full) : []), [data, full])
  const destination = full && focusField ? fields.find(field => field.key === focusField) : undefined
  const destinationKey = destination?.key
  const destinationTab = destination?.tab
  const tabs = useMemo(() => visibleConfigTabs(fields), [fields])
  const qqGroups = useMemo(() => configGroups(fields, 'qq'), [fields])
  const sidebarGroups = useMemo(() => {
    const known = new Set<string>(configSectionGroups.flatMap(([, keys]) => [...keys]))
    const extra = tabs.map(([key]) => key).filter(key => !known.has(key))
    return extra.length ? [...configSectionGroups, ['其它', extra] as const] : configSectionGroups
  }, [tabs])
  useEffect(() => {
    if (appliedFocus.current !== focusField) appliedFocus.current = undefined
    if (full && focusField && tabs.some(([key]) => key === focusField)
      && appliedFocus.current !== focusField) {
      appliedFocus.current = focusField
      setSelected(focusField)
      return
    }
    if (!destinationKey || destinationTab === undefined || busy || appliedFocus.current === destinationKey) return
    appliedFocus.current = destinationKey
    locate({ key: destinationKey, tab: destinationTab })
  }, [full, focusField, destinationKey, destinationTab, busy, tabs])
  const section = tabs.find(([key]) => key === selected)
  const matches = useMemo(
    () => searchConfig(full ? [fontField, ...fields] : fields, search, full),
    [fields, full, search],
  )
  const count = Object.keys(draft.raw).length
  const invalid = Object.keys(draft.errors).length > 0
  const needsPassword = Boolean(data?.password_sections.some(name =>
    Object.keys(draft.values).some(key => key.startsWith(name + '.'))))
  const protectedReset = restoreTarget && data?.password_sections.includes(restoreTarget.section)
  const qqConfig = data && configSection(data.config, 'qq')

  function updateFont(next: 'mixed' | 'pixel' | 'system', restore = false) {
    setFont(next)
    applyFont(next, restore)
  }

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
    catch (failure) { setError(configError(failure)) }
    finally { pending.current = false; setBusy(false) }
  }

  function takePassword() {
    const result = password.current?.value || undefined
    if (password.current) password.current.value = ''
    return result
  }

  function invalidateRelated() {
    void client.invalidateQueries({ queryKey: queryKeys.overview })
    void client.invalidateQueries({ queryKey: queryKeys.inbox })
    void client.invalidateQueries({ queryKey: queryKeys.qqStatus })
    void client.invalidateQueries({ queryKey: queryKeys.people })
    void client.invalidateQueries({ queryKey: queryKeys.persona })
  }

  async function save() {
    if (!data || invalid || !Object.keys(draft.values).length) return
    const currentSession = getAuth()
    if (needsPassword && !password.current?.reportValidity()) return
    const result = await typedPut('/api/config', { changes: nestedChanges(draft.values), password: takePassword() })
    if (getAuth() !== currentSession) return
    updateDraft(emptyDraft())
    invalidateRelated()
    try {
      await query.refetch({ throwOnError: true })
    } finally {
      if (getAuth() === currentSession) setMessage(configReceipt('配置已保存（改了 ' + result.changed.length + ' 项）', result.changed.length > 0, result.restart_required))
    }
  }

  async function restoreField(field: ConfigField, confirmation?: string) {
    if (!data) return
    const currentSession = getAuth()
    const result = await typedPost('/api/config/restore-default',
      { field: field.key, password: confirmation })
    if (getAuth() !== currentSession) return
    client.setQueryData<ConfigData>(configKey, current => current && { ...current,
      config: changeConfigValue(current.config, field, result.value) })
    const next = { raw: { ...draft.raw }, values: { ...draft.values }, errors: { ...draft.errors } }
    delete next.raw[field.key]; delete next.values[field.key]; delete next.errors[field.key]
    updateDraft(next)
    invalidateRelated()
    setMessage(configReceipt('已恢复默认', result.changed, result.restart_required))
    await query.refetch({ throwOnError: true })
  }

  async function confirmRestore(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const confirmedPassword = new FormData(form).get('password')
    if (typeof confirmedPassword !== 'string' || !confirmedPassword) return
    form.reset()
    await perform(async () => {
      const currentSession = getAuth()
      const result = await typedPost('/api/config/restore-defaults', { password: confirmedPassword })
      if (getAuth() !== currentSession || !data) return
      await client.cancelQueries({ queryKey: configKey, exact: true })
      if (getAuth() !== currentSession) return
      client.setQueryData(configKey, { ...data, config: result.config })
      client.removeQueries({ queryKey: draftRoot })
      setDraft(emptyDraft())
      updateFont('pixel', true)
      invalidateRelated()
      setMessage(configReceipt('已恢复全部可恢复运行设置', result.changed.length > 0, result.restart_required))
      restoreDialog.current?.close()
      setRestoreAll(false)
      await query.refetch({ throwOnError: true })
    })
  }

  function discard() {
    setDiscardConfirm(true)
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

  function locate(match: { key: string; tab: string }) {
    setSelected(match.tab)
    setLocated(match.key)
  }

  function clearSearch() {
    setSearch('')
    searchInput.current?.focus()
  }

  function selectSection(key: string) {
    // 旧壳 focusConfigSection 在切换分区时清空搜索，但不把焦点抢回搜索框。
    if (key === selected) return
    setSearch('')
    setSelected(key)
    document.getElementById('cf-details')?.scrollTo({ top: 0 })
  }

  function renderFieldControl(field: ConfigField, isQQ: boolean, dependencyReason?: string, fullLayout = false) {
    const id = fieldId(field.key)
    const error = draft.errors[field.key]
    return <div className={`qq-setting-control${fullLayout && isQQ ? ' cfg-control' : ''}`}>
      {field.key === 'heartbeat.chat_meme_glossary'
        ? <p id={id} tabIndex={-1}>自定义 {data?.chat_meme_glossary_count ?? '条数未知'} 条 · 在数据目录的 config/aureus.toml 中编辑</p>
        : field.source ? <div id={id} tabIndex={-1}><span>{String(field.original)}</span>
          <p>开发默认值 {String(field.defaultValue)} · 来源：{field.source}</p></div>
        : field.readonly ? <div id={id} tabIndex={-1}>
          <FieldControl field={field} raw={undefined} isQQ={isQQ} onChange={() => undefined} /></div>
        : <FieldControl field={field} raw={draft.raw[field.key]} isQQ={isQQ} error={error} dependencyReason={dependencyReason}
          onChange={raw => updateField(field, raw)} />}
      {data?.pending_runtime && Object.hasOwn(data.pending_runtime, field.key) && <details className="config-pending">
        <summary>待重启，查看差异</summary>
        <p>当前运行值为 {configDisplayValue(field, data.pending_runtime[field.key])}</p>
        <p>已保存值为 {configDisplayValue(field, field.original)}</p>
      </details>}
      {dependencyReason && <p id={`${id}-dependency`}>{dependencyReason}</p>}
      {error && <p id={`${id}-error`} role="alert">{error}</p>}
      {field.canRestore && <Button size="sm" className={isQQ ? 'qq-setting-restore' : undefined}
        type="button" disabled={Boolean(dependencyReason)} aria-label={`恢复${field.title}默认值`} onClick={() => setRestoreTarget(field)}>恢复默认</Button>}
    </div>
  }

  function renderField(field: ConfigField) {
    const id = fieldId(field.key)
    const isQQ = field.tab === 'qq'
    const effect = configFieldEffect(field)
    const dependencyReason = configDependencyReason(field, data, draft.raw)
    const control = renderFieldControl(field, isQQ, dependencyReason)
    if (!isQQ) return <div key={field.key} className="qq-setting-row">
      <div><label htmlFor={field.readonly ? undefined : id}>{field.title}</label><small>{effect}</small>
        <p id={`${id}-hint`}>{[field.hint, field.readonlyReason].filter(Boolean).join(' ')}</p><code>{field.key}</code></div>
      {control}
    </div>
    return <div key={field.key} className="qq-setting-row cfg-field">
      <div className="qq-setting-name">
        <label className="qq-setting-term" htmlFor={field.readonly ? undefined : id} tabIndex={0}
          aria-describedby={dependencyReason ? `${id}-help ${id}-dependency` : `${id}-help`}>{field.title}
          <span className="qq-setting-help" id={`${id}-help`} role="tooltip"><b aria-hidden="true">i</b>{field.hint} {dependencyReason ?? field.readonlyReason ?? `${effect}。`}</span>
        </label><Badge className="qq-setting-tag">{effect}</Badge>
        <span className="qq-setting-hint" id={`${id}-hint`}>{field.hint}</span><code>{field.key}</code></div>
      {control}</div>
  }

  const searchState = search.trim()
    ? matches.length ? `找到 ${matches.length} 项设置。` : '没有匹配的设置，可清空搜索返回。' : ''
  const draftCounts = useMemo(() => {
    const counts = new Map<string, number>()
    for (const field of fields) {
      if (field.key in draft.raw) counts.set(field.tab, (counts.get(field.tab) ?? 0) + 1)
    }
    return counts
  }, [fields, draft.raw])

  // 完整设置页沿用旧壳 cfg-field 的结构：名称行（带提示的术语、生效方式标签、键路径）加控件行。
  function renderFullField(field: ConfigField) {
    const id = fieldId(field.key)
    const isQQ = field.tab === 'qq'
    const effect = configFieldEffect(field)
    const dependencyReason = configDependencyReason(field, data, draft.raw)
    const control = renderFieldControl(field, isQQ, dependencyReason, true)
    if (isQQ) return <div key={field.key} className="qq-setting-row cfg-field">
      <div className="qq-setting-name name">
        <label className="qq-setting-term setting-term" htmlFor={field.readonly ? undefined : id} tabIndex={0}
          aria-describedby={dependencyReason ? `${id}-help ${id}-dependency` : `${id}-help`}>{field.title}
          <span className="qq-setting-help setting-help" id={`${id}-help`} role="tooltip"><b aria-hidden="true">i</b>{field.hint} {dependencyReason ?? field.readonlyReason ?? `${effect}。`}</span>
        </label>{' '}
        <Badge className="qq-setting-tag">{effect}</Badge>
        <details className="cfg-tech"><summary aria-label="技术信息" /><code className="mono cfg-path">{field.key}</code></details>
      </div>
      {control}
    </div>
    return <div key={field.key} className="qq-setting-row cfg-field">
      <div className="qq-setting-name">
        <label className="qq-setting-term setting-term" htmlFor={field.readonly ? undefined : id} tabIndex={0}
          aria-describedby={dependencyReason ? `${id}-help ${id}-dependency` : `${id}-help`}>{field.title}
          <span className="setting-help" id={`${id}-help`} role="tooltip"><b aria-hidden="true">i</b>{field.hint} {dependencyReason ?? field.readonlyReason ?? `${effect}。`}</span>
        </label>{' '}
        <Badge>{effect}</Badge>
        <p id={`${id}-hint`} className="qq-setting-hint">{field.hint}</p>
        <details className="cfg-tech"><summary aria-label="技术信息" /><code className="mono cfg-path">{field.key}</code></details>
      </div>
      {control}
    </div>
  }

  const searchKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.nativeEvent.isComposing) return
    const buttons = Array.from(results.current?.querySelectorAll<HTMLButtonElement>('button[data-result]') ?? [])
    const index = buttons.indexOf(document.activeElement as HTMLButtonElement)
    if (event.key === 'Escape' && search) clearSearch()
    else if (event.key === 'Enter' && event.target === searchInput.current && matches[0]) locate(matches[0])
    else if (event.key === 'ArrowDown' && buttons[index + 1]) buttons[index + 1].focus()
    else if (event.key === 'ArrowUp' && index >= 0) (buttons[index - 1] ?? searchInput.current)?.focus()
    else return
    event.preventDefault()
  }

  return <section className={`inbox-qq-settings${full ? ' full-config-settings' : ''}`} aria-labelledby="inbox-qq-settings-title">
    {full ? <div className="page-head full-config-head-row ui-header-stitch">
      <div><h1 id="inbox-qq-settings-title" tabIndex={-1} ref={heading}>设置</h1></div>
      <Inline className="config-toolbar config-head-actions">
        <ThemeToggle />
        <Button type="button" disabled={busy} onClick={requestPasswordChange}>修改密码</Button>
        <Button type="button" disabled={busy} onClick={() => void perform(async () => {
          await apiData('/api/open-config-folder', { method: 'POST' }); setMessage('已打开配置文件夹。')
        })}>打开配置文件夹</Button>
        <Button type="button" variant="danger" disabled={busy || !data} onClick={() => { setError(''); setRestoreAll(true) }}>恢复默认设置</Button>
        <Button type="button" disabled={busy || (!count && !invalid)} onClick={discard}>放弃修改</Button>
        <Button type="button" variant="primary" disabled={busy || invalid || !Object.keys(draft.values).length} onClick={() => void perform(save)}>保存</Button>
      </Inline>
      <span className="config-draft-status" role="status">未保存 {count} 项</span>
    </div> : <header><h1 id="inbox-qq-settings-title" tabIndex={-1} ref={heading}>QQ 设置</h1>
      {onBack && <Button type="button" onClick={onBack} disabled={busy}>返回平台桌面</Button>}</header>}
    {!full && <p>连接、会话范围、QQ 原生动作与 QQ 空间。</p>}
    {full && focusField && !destination && data && <p role="status">该设置已移至收件箱的平台设置，请右键 QQ 图标查看。</p>}
    {query.isPending && <p role="status">正在读取设置…</p>}
    {query.error && <div role="alert">{configError(query.error)} <Button type="button" disabled={busy || query.isFetching} onClick={() => void runActiveRequest(() => query.refetch())}>重试读取设置</Button></div>}
    {data && <>
      {!data.exists && <p role="status">配置文件尚未生成；下列为服务端当前生效的配置默认值。</p>}
      {!full && <div className="qq-settings-toolbar"><Button type="button" disabled={busy} onClick={() => void perform(async () => {
        await apiData('/api/open-config-folder', { method: 'POST' }); setMessage('已打开配置文件夹。')
      })}>打开配置文件夹</Button>
        <Button type="button" disabled={busy} onClick={() => { setError(''); setRestoreAll(true) }}>恢复全部默认设置（全站）</Button></div>}
      {full ? <div className="full-config-workarea cfg-layout">
        <aside id="cf-sidebar" className="config-sidebar cfg-sidebar card" onKeyDown={searchKeyDown}>
          <form className="qq-settings-search-area cfg-search" role="search" autoComplete="off" onSubmit={event => event.preventDefault()}>
            <label className="cfg-search-label" htmlFor="cf-search">搜索设置</label>
            <Input id="cf-search" ref={searchInput} type="search" name="settings-search" autoComplete="off" disabled={busy} value={search}
              aria-label="搜索设置" aria-controls="cf-search-results" placeholder="搜索设置"
              onChange={event => setSearch(event.target.value)} />
            <Button type="button" size="sm" hidden={!search} disabled={busy} onClick={clearSearch} aria-label="清空设置搜索">清空</Button>
          </form>
          <div id="cf-search-state" className="cfg-search-state" role="status">{searchState}</div>
          <div id="cf-search-results" ref={results} className="cfg-search-results" hidden={!matches.length}
            role="region" aria-label="设置搜索结果">
            {matches.map(match => {
              return <Button variant="ghost" data-motion-press="none" type="button" data-result key={match.key} className="nav-item" disabled={busy} onClick={() => locate(match)}>
                <span>{match.key === fontField.key ? fontField.title
                  : fields.find(field => field.key === match.key)?.title ?? match.title}</span>
                <span className="cfg-path">{[...match.path, match.key].join(' · ')}</span>
              </Button>
            })}
          </div>
          <ScrollEdge><nav ref={tabList} className="cfg-tabs config-sections" aria-label="设置分区">
            {sidebarGroups.map(([group, keys]) => {
              const groupTabs = tabs.filter(([key]) => keys.some(candidate => candidate === key))
              if (!groupTabs.length) return null
              return <section className="config-group" key={group}>
                <h2 className="config-group-title">{group}</h2>
                {groupTabs.map(([key, title]) => {
                  const drafts = draftCounts.get(key) ?? 0
                  return <Button variant="ghost" data-motion-press="none" type="button" key={key} className="nav-item" aria-current={selected === key}
                    aria-disabled={selected === key} disabled={busy} onClick={() => selectSection(key)}>
                    <span>{title}</span>{drafts ? <span className="count">改了 {drafts} 项</span> : null}
                  </Button>
                })}
              </section>
            })}
          </nav></ScrollEdge>
        </aside>
        <ScrollEdge className="qq-settings-detail-column cfg-detail-column">
          <fieldset id="cf-details" className="qq-settings-fields cfg-details" role="region" aria-label="设置项"
            tabIndex={0} disabled={busy}>
            <legend className="console-sr-only">配置字段</legend>
            <Stack className="config-detail-stack">
              {needsPassword && <div className="banner config-toolbar">
                你改动了「安全」或「网页」里的项，要输入当前密码：
                <label className="config-password-field"><span className="config-password-label">当前网页密码</span><Input ref={password} required type="password" aria-label="当前网页密码"
                  placeholder="当前密码" autoComplete="current-password" disabled={busy} /></label>
              </div>}
              <div className="card">
                <div className="card-head cfg-section-head">
                  <div><h3>{selected === 'qq' ? 'QQ 设置' : section?.[1] ?? ''}</h3>
                    <div className="mono cfg-path">{selected}</div></div>
                </div>
                {selected === 'qq' ? <>
                  <section className="cfg-qq-summary" aria-label="QQ 通道状态"><h4>通道状态</h4>
                    <p>配置开关：{qqConfig?.enabled ? '已开启' : '未开启'} · 连接状态：{status.data && status.data.available !== false && !status.error
                      ? status.data.connected ? '已连接' : status.data.enabled ? '未连接' : '未开启' : '未提供实时信息'}</p>
                    <p>机器人账号：{qqConfig?.account_id ? `••••${String(qqConfig.account_id).slice(-4)}` : '未配置'} · 配置允许群：
                      {qqConfig?.allowed_group_id ? `••••${String(qqConfig.allowed_group_id).slice(-4)}` : '未限定群号'}</p>
                    {status.data?.last_error && !status.error && <p>最近错误：{status.data.last_error}</p>}
                    {status.error && <p role="alert">{configError(status.error)}</p>}
                  </section>
                  {qqGroups.map(({ key: group, title, description, fields: groupFields }) => <section key={group}
                    className="qq-settings-group cfg-qq-group" data-qq-group={group} aria-label={title}>
                    <h4>{title}</h4><p className="muted">{description}</p>
                    <small className="cfg-path">{groupFields.some(field => !field.readonly && field.effect === 'restart') ? '保存配置后重启生效'
                      : groupFields.some(field => !field.readonly) ? '保存配置后立即生效' : '配置只读'}</small>
                    <div className="qq-settings-grid cfg-qq-fields">{groupFields.map(renderFullField)}</div>
                    {group === 'connection' && session.data?.qq_link && !session.error
                      && <section className="qq-settings-link" aria-label="QQ 账号关联">
                      <h3>QQ 账号关联</h3>
                      <p>绑定本人的 QQ 账号。在网页生成验证码后，到 QQ 私聊本助手并发送验证命令。</p>
                      <form className="row" onSubmit={event => void linkAccount(event)}><label>本人的 QQ 号<Input name="account_id" inputMode="numeric" pattern="[1-9][0-9]{0,19}" required /></label>
                        <Button type="submit" >生成验证码</Button></form>
                      {challenge && <div><label>到 QQ 私聊发送的验证命令<Input readOnly value={challenge.command} /></label>
                        <p>验证码有效期 {challenge.expires_in} 秒（通常为 5 分钟）。到 QQ 私聊发送后，再回网页确认。</p>
                        <Button type="button" variant="primary" onClick={() => void perform(() => finishLink(true))}>确认已发送</Button>
                        <Button type="button" onClick={() => void perform(() => finishLink(false))}>撤销验证码</Button></div>}
                    </section>}
                  </section>)}
                </> : <section className="cfg-section-body" aria-label={section?.[1]}>
                  {fields.some(field => field.tab === selected && field.source) && <p className="muted">恢复只读项时，在 config/aureus.toml 的 [{selected}] 节只删除对应的键值行，保留其他项，保存后重启。</p>}
                  <div className="cfg-fields">
                    {selected === '' && <div className="qq-setting-row cfg-field">
                      <div className="qq-setting-name">
                        <label className="qq-setting-term setting-term" htmlFor={fieldId(fontField.key)} tabIndex={0}
                          aria-describedby="config-font-help">{fontField.title}
                          <span className="setting-help" id="config-font-help" role="tooltip"><b aria-hidden="true">i</b>{fontField.hint}</span>
                        </label>{' '}
                        <Badge>立即生效</Badge>
                        <p id="config-font-hint" className="qq-setting-hint">{fontField.hint}</p>
                        <details className="cfg-tech"><summary aria-label="技术信息" /><code className="mono cfg-path">{fontField.key}</code></details>
                      </div>
                      <div className="qq-setting-control">
                        <Select id={fieldId(fontField.key)} aria-describedby="config-font-hint" value={font}
                          onChange={event => updateFont(event.target.value as 'mixed' | 'pixel' | 'system')}>
                          <option value="pixel">全部像素（默认）</option><option value="mixed">混合</option><option value="system">全部系统</option></Select>
                        <Button type="button" size="sm" aria-label="恢复界面字体默认值" onClick={() => updateFont('pixel', true)}>恢复默认</Button>
                      </div>
                    </div>}
                    {configGroups(fields, selected).map(({ key, title, fields: groupFields }) => key
                      ? <section key={key} aria-label={title}><h4>{title}</h4>{groupFields.map(renderFullField)}</section>
                      : groupFields.map(renderFullField))}
                  </div>
                  {selected === '' && <AppearancePanel />}
                </section>}
              </div>
            </Stack>
          </fieldset>
          {selected === 'qq' && <footer className="qq-settings-save cfg-qq-footer" aria-label="QQ 设置操作">
            <span role="status">未保存 {count} 项</span>
            <Button type="button" disabled={busy || !count} onClick={discard}>放弃修改</Button>
            <Button type="button" variant="primary" disabled={busy || invalid || !Object.keys(draft.values).length} onClick={() => void perform(save)}>保存</Button>
          </footer>}
        </ScrollEdge>
      </div> : <div className="qq-settings-workarea">
      <aside className="config-sidebar"><div className="qq-settings-search-area" onKeyDown={searchKeyDown}>
        <label className="qq-settings-search">搜索 QQ 设置<Input ref={searchInput} type="search" disabled={busy} value={search} onChange={event => setSearch(event.target.value)} /></label>
        {search.trim() && <div className="qq-settings-results" aria-label="设置搜索结果" ref={results}>
          <p role="status">{matches.length ? `找到 ${matches.length} 项设置。` : '没有匹配的设置，可清空搜索返回。'}</p>
          {matches.map(match => <Button variant="ghost" data-motion-press="none" type="button" data-result key={match.key} disabled={busy} onClick={() => locate(match)}>{match.title}</Button>)}
          <Button type="button" disabled={busy} onClick={clearSearch}>清空搜索</Button>
        </div>}
      </div>
      </aside>
      <div className="qq-settings-detail-column">
      {selected === 'qq' && <section className="qq-settings-status" aria-label="QQ 通道状态"><h2>通道状态</h2>
        <p>配置开关：{qqConfig?.enabled ? '已开启' : '未开启'} · 连接状态：{status.data && status.data.available !== false && !status.error
          ? status.data.connected ? '已连接' : status.data.enabled ? '未连接' : '未开启' : '未提供实时信息'}</p>
        <p>机器人账号：{qqConfig?.account_id ? `••••${String(qqConfig.account_id).slice(-4)}` : '未配置'} · 配置允许群：
          {qqConfig?.allowed_group_id ? `••••${String(qqConfig.allowed_group_id).slice(-4)}` : '未限定群号'}</p>
        {status.data?.last_error && !status.error && <p>最近错误：{status.data.last_error}</p>}
        {status.error && <p role="alert">{configError(status.error)}</p>}
      </section>}
      <fieldset disabled={busy} className="qq-settings-fields"><legend className="console-sr-only">配置字段</legend>
        {selected === 'qq' && <section className="qq-settings-page">
        {qqGroups.map(({ key: group, title, description, fields: groupFields }) => <section key={group} className="qq-settings-group"
          data-qq-group={group} aria-label={title}>
          <h2>{title}</h2><p>{description}</p>
          <div className="qq-settings-grid">{groupFields.map(renderField)}</div>
          {group === 'connection' && <section className="qq-settings-link" aria-label="QQ 账号关联">
            <h3>QQ 账号关联</h3>
            {session.error && <p role="alert">{configError(session.error)}</p>}
            {session.data?.qq_link && !session.error ? <>
              <p>绑定本人的 QQ 账号。在网页生成验证码后，到 QQ 私聊本助手并发送验证命令。</p>
              <form onSubmit={event => void linkAccount(event)}><label>本人的 QQ 号<Input name="account_id" inputMode="numeric" pattern="[1-9][0-9]{0,19}" required /></label>
                <Button type="submit">生成验证码</Button></form>
              {challenge && <div><label>到 QQ 私聊发送的验证命令<Input readOnly value={challenge.command} /></label>
                <p>验证码有效期 {challenge.expires_in} 秒（通常为 5 分钟）。到 QQ 私聊发送后，再回网页确认。</p>
                <Button type="button" onClick={() => void perform(() => finishLink(true))}>确认已发送</Button>
                <Button type="button" onClick={() => void perform(() => finishLink(false))}>撤销验证码</Button></div>}
            </> : !session.isPending && !session.error && <p>当前会话未开放 QQ 账号关联。</p>}
          </section>}
        </section>)}
        </section>}
      </fieldset>
      <footer className="qq-settings-save"><span role="status">未保存 {count} 项</span>
        {needsPassword && <label>当前网页密码<Input type="password" required ref={password} autoComplete="current-password" disabled={busy} /></label>}
        <Button type="button" disabled={busy || !count} onClick={discard}>放弃修改</Button>
        <Button type="button" disabled={busy || invalid || !Object.keys(draft.values).length} onClick={() => void perform(save)}>保存设置</Button></footer>
      </div>
      </div>}
    </>}
    <div className="config-feedback">
      {pendingCount > 0 && <p role="status">全站有 {pendingCount} 项已保存的设置与当前运行值不同，重启后生效。</p>}
      {message && <p role="status">{message}</p>}
      {!restoreAll && error && <p role="alert">{error}</p>}
    </div>
    {restoreAll && <dialog closedby={busy ? 'closerequest' : 'any'} ref={restoreDialog} className="ui-dialog" aria-labelledby="qq-restore-title" aria-describedby="qq-restore-scope"
      onCancel={event => { if (busy) event.preventDefault() }} onClose={() => setRestoreAll(false)}>
      <div className="ui-dialog-head"><h2 id="qq-restore-title">恢复全部默认设置（全站）</h2></div>
      <div id="qq-restore-scope" className="ui-dialog-body">
        <p>全部已保存的可恢复运行设置将恢复为默认值，重启后生效；此浏览器的界面字体会立即恢复为默认像素体，未保存的修改会丢弃。范围涵盖全站运行配置，不仅限于 QQ。</p>
        <p>只读项、没有默认值的设置、账户凭据和绑定、人设、密钥、模型及其它页面的配置和数据均保留。</p>
      </div>
      <form onSubmit={event => void confirmRestore(event)} className="ui-dialog-body">
        <label>当前密码<Input name="password" type="password" autoComplete="current-password" required disabled={busy} /></label>
        {error && <p role="alert">{error}</p>}
        <div className="ui-dialog-actions">
          <Button type="button" disabled={busy} autoFocus onClick={() => { restoreDialog.current?.close(); setRestoreAll(false) }}>取消</Button>
          <Button type="submit" variant="danger" disabled={busy}>确认恢复全部默认</Button>
        </div>
      </form>
    </dialog>}
    <ConfirmDialog
      open={Boolean(restoreTarget)}
      title="恢复默认设置"
      message={restoreTarget && <>
        <p>确定要将「{restoreTarget.title}」恢复为默认值吗？未保存的该项草稿会被丢弃。</p>
        {protectedReset && <label>当前网页密码<Input ref={resetPassword} required type="password" autoComplete="current-password" disabled={busy} /></label>}
      </>}
      confirmLabel="确认恢复"
      cancelLabel="取消"
      danger
      pending={busy}
      onCancel={() => setRestoreTarget(undefined)}
      onConfirm={() => {
        const target = restoreTarget
        if (protectedReset && !resetPassword.current?.reportValidity()) return
        const confirmation = protectedReset ? resetPassword.current?.value : undefined
        if (resetPassword.current) resetPassword.current.value = ''
        setRestoreTarget(undefined)
        if (target) void perform(() => restoreField(target, confirmation))
      }}
    />
    <ConfirmDialog
      open={discardConfirm}
      title="放弃未保存修改"
      message="确定要放弃当前页面未保存的改动吗？"
      confirmLabel="放弃修改"
      cancelLabel="继续编辑"
      danger
      pending={busy}
      onCancel={() => setDiscardConfirm(false)}
      onConfirm={() => {
        setDiscardConfirm(false)
        void perform(async () => {
          const currentSession = getAuth()
          await query.refetch({ throwOnError: true })
          if (getAuth() !== currentSession) return
          updateDraft(emptyDraft())
          setMessage('已放弃未保存的修改。')
        })
      }}
    />
  </section>
}
