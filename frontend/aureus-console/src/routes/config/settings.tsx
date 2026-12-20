import { SpeechPreview, TypoCorrection } from './speech-preview'
import { BodyTopic } from './body-settings'
import { QzoneSettingsRows } from './qzone-settings'
import { OwnerVerification, type Challenge } from './owner-verification'
import { Badge, Button, Inline, Input, ScrollEdge, Select, Stack } from '../../ui'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent, KeyboardEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'

import { apiData, jsonPost } from '../../lib/api'
import { typedGet, typedPost } from '../../lib/typed-api'
import { getAuth, requestPasswordChange } from '../../lib/auth'
import { queryKeys, platformStatusRefresh, platformStatusSignal } from '../../lib/query'
import { focusAfterRouteEntrance } from '../../lib/route-focus'
import { runActiveRequest, useInitialReadWait } from '../../lib/wait'
import { applyFont, currentFont } from '../../lib/font'
import { ThemeToggle } from '../../Shell'
import { ConfirmDialog } from '../../ui/ConfirmDialog'
import { accessDenied, challengeKey, changeConfigValue, configError, configReceipt, configFields, configGroups, configKey, configOptions, configSection, fontField } from './config-data'
import type { ConfigData, ConfigField } from './config-data'
import { destinations, editors, isPlatformField, scenarioFor, searchDestinations, settingKey, type Editor } from './destinations'
import { AppearancePanel } from './AppearancePanel'
import { ResetPreview, resetValue, type ResetReview } from './reset-preview'
import { draftRoot, editDraft, emptyDraft, globalDraft, invalidateRelated, qqDraft, removeFields, requiresReview,
  runtimeEditor, type Draft, type Entry } from './runtime-draft'
import { modelsOptions } from '../models/models-data'
import { fieldId, FieldHelp, renderControls } from './settings-controls'
import './settings.css'

export { FieldControl } from './settings-controls'

export default function RuntimeSettings({ onBack, focusField, openEditor, openPlatform }: {
  onBack?: () => void; focusField?: string; openEditor?: (editor: Editor) => void; openPlatform?: (key: string) => void
}) {
  const full = onBack === undefined
  const draftKey = full ? globalDraft : qqDraft
  const client = useQueryClient()
  const draft = useQuery<Draft>({ queryKey: draftKey, queryFn: emptyDraft, enabled: false, gcTime: Infinity }).data ?? emptyDraft()
  const query = useQuery(configOptions)
  const denied = accessDenied(query.error)
  const data = denied ? undefined : query.data
  useEffect(() => {
    if (!denied) return
    client.removeQueries({ queryKey: draftRoot })
  }, [client, denied])
  useInitialReadWait(query.isFetching, data !== undefined)
  const [selected, setSelected] = useState(full ? 'basics' : 'qq')
  const [returnTo, setReturnTo] = useState<string>()
  const [located, setLocated] = useState<string>()
  const appliedFocus = useRef<string>(undefined)
  const [font, setFont] = useState(currentFont)
  const [previousFont, setPreviousFont] = useState<ReturnType<typeof currentFont>>()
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
  const [review, setReview] = useState<ResetReview>()
  const [reviewEdits, setReviewEdits] = useState(false)
  const [restoreTarget, showRestore] = useState<ConfigField>()
  function setRestoreTarget(field?: ConfigField) {
    if (field && draft.pending) { setError('正在保存，请稍后再恢复。'); return }
    showRestore(field)
  }
  const [discardConfirm, setDiscardConfirm] = useState(false)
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
    if (!located) return
    const target = document.getElementById(fieldId(located))
    if (!target) {
      setLocated(undefined)
      return
    }
    const advanced = target.closest('details')
    if (advanced) advanced.open = true
    return focusAfterRouteEntrance(target, element => {
      element.closest('.qq-setting-row')?.scrollIntoView({ block: 'center', inline: 'nearest' })
      const focus = element.matches(':disabled') ? element.closest<HTMLElement>('.qq-setting-row') : element
      if (focus) {
        if (focus !== element) focus.tabIndex = -1
        focus.focus({ preventScroll: true })
      }
      setLocated(undefined)
    })
  }, [located, selected])
  // 窄屏分区导航横向滚动；深链或保存后让当前分区保持可见（旧壳 focusConfigSection 同样会带入视野）。
  useEffect(() => {
    tabList.current?.querySelector<HTMLElement>('[aria-current="true"]')
      ?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }, [selected, full, data])
  const inventory = useMemo(() => data ? configFields(data) : [], [data])
  const fields = useMemo(() => inventory.filter(field => isPlatformField(field) !== full), [inventory, full])
  const platform = useMemo(() => inventory.filter(isPlatformField), [inventory])
  const qqGroups = useMemo(() => configGroups(platform.map(field => ({ ...field, tab: 'qq' })), 'qq'), [platform])
  const section = destinations.find(([key]) => key === selected)
  const sections = useMemo(() => {
    const groups = new Map<string, { normal: ConfigField[]; advanced: ConfigField[] }>()
    for (const field of fields) {
      const { destination, group, advanced } = scenarioFor(field)
      if (destination !== selected) continue
      const area = groups.get(group) ?? { normal: [], advanced: [] }
      area[advanced ? 'advanced' : 'normal'].push(field)
      groups.set(group, area)
    }
    return [...groups.entries()]
  }, [fields, selected])
  const destination = focusField && (full ? inventory : fields).find(field => field.key === settingKey(focusField))
  const legacySection = focusField === 'qq' ? inventory.find(field => field.key === 'qq.account_id')
    : focusField && inventory.find(field => field.tab === focusField ||
    (focusField === 'qzone' && field.section === 'qzone'))
  const directTab = destinations.find(([key]) => key === focusField)
  const directEditor = editors.find(editor => editor[3] && editor[3] === focusField)
  const known = destination || legacySection || directTab || directEditor || focusField === fontField.key
  useEffect(() => {
    if (!data || !focusField || busy || appliedFocus.current === focusField) return
    appliedFocus.current = focusField
    if (destination) locate(destination)
    else if (full && directTab) setSelected(directTab[0])
    else if (full && directEditor) openEditor?.(directEditor)
    else if (full && legacySection) locate(legacySection)
    else if (full && focusField === fontField.key) locate(fontField)
  }, [data, full, focusField, destination, directTab, directEditor, legacySection, busy])
  const matches = useMemo(() => searchDestinations(full ? inventory : fields, search, full), [fields, inventory, full, search])
  const count = Object.keys(draft.raw).length
  const editor = runtimeEditor(client, draftKey, fields)
  const reviewing = Boolean(reviewEdits || discardConfirm || restoreTarget || review || busy)
  useEffect(() => {
    if (!reviewing) return
    editor.pause()
    return () => {
      const latest = editor.read()
      if (latest && Object.keys(latest.raw).length) editor.schedule(latest, false)
    }
  }, [reviewing, client, draftKey])
  const changedFields = fields.filter(field => field.key in draft.values)
  const confirmation = data && changedFields.some(field => draft.reviewKeys?.includes(field.key) || requiresReview(field, draft.values[field.key], data))
  const saving = Boolean(draft.pending)
  const controlsBlocked = busy || saving
  const invalid = Object.keys(draft.errors).length > 0
  useEffect(() => {
    if (!count && !saving) return
    const protect = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', protect)
    return () => window.removeEventListener('beforeunload', protect)
  }, [count, saving])
  const needsPassword = Boolean(data?.password_sections.some(name =>
    Object.keys(draft.values).some(key => key.startsWith(name + '.'))))
  const protectedReset = restoreTarget && (data?.password_sections.includes(restoreTarget.section)
    || data?.protected_resets?.includes(restoreTarget.key))
  const reductions = fields.filter(field => data?.retention_warnings?.[field.key]
    && Number(draft.values[field.key]) < Number(field.original))
  const value = (key: string) => key in draft.errors ? '待修正' : Object.hasOwn(draft.values, key)
    ? draft.values[key] : inventory.find(field => field.key === key)?.original
  const qqConfig = data && configSection(data.config, 'qq')

  function updateFont(next: 'mixed' | 'pixel' | 'system', restore = false) {
    if (font !== next) setPreviousFont(font)
    setFont(next)
    applyFont(next, restore)
  }

  function updateFields(entries: Entry[]) {
    setError('')
    setMessage('')
    const next = editDraft(editor.read() ?? emptyDraft(), entries)
    const immediate = entries.every(([field]) => field.schema.type === 'boolean' || field.schema.enum
      || field.key === 'time.timezone')
    const keys = entries.map(([field]) => field.key)
    if (entries.length > 1 && entries.some(([field]) => next.errors[field.key] ||
      data && requiresReview(field, next.values[field.key], data))) next.reviewKeys = [...(next.reviewKeys ?? []), ...keys]
    editor.schedule(next, Boolean(immediate), keys)
  }
  function updateField(field: ConfigField, raw: string | boolean) { updateFields([[field, raw]]) }
  function discardField(field: ConfigField) {
    if (saving) { setError('正在保存，请稍后再放弃。'); return }
    editor.schedule({ ...removeFields(draft, [field.key]), failed: undefined }, false)
  }
  function undo() {
    const undo = draft.undo
    if (!undo || controlsBlocked) return
    const affected = fields.filter(field => field.key in undo.saved)
    if (affected.some(field => field.key in draft.raw || JSON.stringify(field.original) !== JSON.stringify(undo.saved[field.key]))) {
      setError('这些设置已变更或正在编辑，请先核对，不能覆盖。')
      return
    }
    const entries: Entry[] = affected.map(field => {
      const value = undo.previous[field.key]
      const raw = typeof value === 'boolean' ? value : value == null ? '' : Array.isArray(value) && field.key === 'heartbeat.qq_reaction_allowed_ids'
        ? value.join(', ') : typeof value === 'object' ? JSON.stringify(value) : String(value)
      return [field, raw]
    })
    updateFields(entries)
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

  function save(confirmed = false) {
    if (!data || controlsBlocked || !changedFields.length) return
    if (needsPassword && !password.current?.reportValidity()) return
    if (confirmation && !confirmed) { setReviewEdits(true); return }
    setReviewEdits(false)
    setMessage('')
    setError('')
    void editor.save(changedFields.map(field => field.key), takePassword(), reductions.length > 0)
  }

  async function restoreField(field: ConfigField, confirmation?: string) {
    if (!data) return
    const currentSession = getAuth()
    const result = await typedPost('/api/config/restore-default',
      { field: field.key, expected: { [field.key]: field.original }, password: confirmation })
    if (getAuth() !== currentSession) return
    client.setQueryData<ConfigData>(configKey, current => current && { ...current,
      config: changeConfigValue(current.config, field, result.value) })
    const next = removeFields(editor.read() ?? draft, [field.key])
    editor.write({ ...next, receipt: undefined, failed: undefined, undo: result.changed
      ? { previous: { [field.key]: field.original }, saved: { [field.key]: result.value } } : next.undo })
    invalidateRelated(client)
    setMessage(configReceipt('已恢复默认', result.changed, result.restart_required))
    await query.refetch({ throwOnError: true })
  }

  async function previewReset(scope: 'ordinary' | 'protected' | 'section') {
    if (!data || !full || saving) return
    const currentSession = getAuth()
    const request = { protected: scope === 'protected',
      fields: scope === 'section' ? fields.filter(field => scenarioFor(field).destination === selected).map(field => field.key) : undefined }
    const preview = await typedPost('/api/config/restore-defaults/preview', request)
    if (getAuth() !== currentSession) return
    const title = scope === 'section' ? '恢复本分区普通偏好' : scope === 'ordinary' ? '恢复全站普通偏好' : '恢复全站受保护设置'
    setReview({ ...preview, title, scope: request })
  }

  async function confirmRestore(password: string) {
    if (!review || !data) return
    const currentSession = getAuth()
    const result = await typedPost('/api/config/restore-defaults', { ...review.scope, snapshot: review.snapshot, password })
    if (getAuth() !== currentSession) return
    await client.cancelQueries({ queryKey: configKey, exact: true })
    if (getAuth() !== currentSession) return
    client.setQueryData(configKey, { ...data, config: result.config })
    invalidateRelated(client)
    setMessage(configReceipt('已恢复核对过的设置', result.changed.length > 0, result.restart_required))
    setReview(undefined)
    editor.write({ ...draft, receipt: undefined, undo: undefined })
    await query.refetch({ throwOnError: true })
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
    if (!challenge) return
    const result = confirm
      ? await apiData<{ account_id: string }>('/api/qq-link/confirm', jsonPost({ challenge_id: challenge.challenge_id }))
      : await apiData<{ ok: boolean }>('/api/qq-link', { method: 'DELETE' })
    if (getAuth() !== currentSession) return
    client.setQueryData(challengeKey, null)
    setMessage('account_id' in result ? `已授予主人权限 · QQ ${result.account_id}` : '验证码已撤销。')
  }

  function locate(match: { key: string; editor?: Editor }) {
    if (match.editor) { openEditor?.(match.editor); return }
    const field = inventory.find(candidate => candidate.key === match.key)
    if (full && field && isPlatformField(field)) { openPlatform?.(field.key); return }
    const next = full ? field ? scenarioFor(field).destination : 'basics' : 'qq'
    if (search.trim() && selected !== next) setReturnTo(selected)
    setSelected(next)
    setLocated(match.key)
    setSearch('')
  }

  function clearSearch() {
    setSearch('')
    searchInput.current?.focus()
  }

  function selectSection(key: string) {
    // 旧壳 focusConfigSection 在切换分区时清空搜索，但不把焦点抢回搜索框。
    setReturnTo(undefined)
    if (key === selected) return
    setSearch('')
    setSelected(key)
    document.getElementById('cf-details')?.scrollTo({ top: 0 })
  }

  const models = useQuery({ ...modelsOptions, enabled: Boolean(data) && full, staleTime: 30_000 })
  const { renderField, renderFullField } = renderControls({
    data, fields, draft, updateField, updateFields, discardField, setRestoreTarget, locate, models: models.isError ? undefined : models.data,
  })

  const searchState = search.trim()
    ? matches.length ? `找到 ${matches.length} 项设置。` : '没有匹配的设置，可清空搜索返回。' : ''
  const draftCounts = useMemo(() => {
    const counts = new Map<string, number>()
    for (const field of fields) {
      const tab = scenarioFor(field).destination
      if (field.key in draft.raw) counts.set(tab, (counts.get(tab) ?? 0) + 1)
    }
    return counts
  }, [fields, draft.raw])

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
        <Button type="button" disabled={controlsBlocked || (!count && !invalid)} onClick={discard}>放弃修改</Button>
        <Button type="button" variant="primary" disabled={controlsBlocked || !changedFields.length || invalid} onClick={() => save()}>{confirmation ? '核对后保存' : draft.failed ? '重试保存' : '立即保存'}</Button>
      </Inline>
      <span className="config-draft-status" role="status">{saving ? '正在保存' : '未保存'} {count} 项</span>
    </div> : <header><h1 id="inbox-qq-settings-title" tabIndex={-1} ref={heading}>QQ 设置</h1>
      {onBack && <Button type="button" onClick={onBack} disabled={busy}>返回平台桌面</Button>}</header>}
    {!full && <p>连接、会话范围、QQ 原生动作与 QQ 空间。</p>}
    {focusField && !known && data && <p role="status">未找到此设置，请使用设置名称或关键词搜索。</p>}
    {query.isPending && <p role="status">正在读取设置…</p>}
    {query.error && <div role="alert">{configError(query.error)} <Button type="button" disabled={busy || query.isFetching} onClick={() => void runActiveRequest(() => query.refetch())}>重试读取设置</Button></div>}
    {data && <>
      {!data.exists && <p role="status">配置文件尚未生成；下列为服务端当前生效的配置默认值。</p>}
      {!full && <div className="qq-settings-toolbar"><Button type="button" disabled={busy} onClick={() => void perform(async () => {
        await apiData('/api/open-config-folder', { method: 'POST' }); setMessage('已打开配置文件夹。')
      })}>打开配置文件夹</Button>
      </div>}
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
            {destinations.map(([key, title]) => {
              const drafts = draftCounts.get(key) ?? 0
              return <Button variant="ghost" data-motion-press="none" type="button" key={key} className="nav-item" aria-current={selected === key}
                aria-disabled={selected === key} disabled={busy} onClick={() => selectSection(key)}>
                <span>{title}</span>{drafts ? <span className="count">改了 {drafts} 项</span> : null}
              </Button>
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
                  <div><h3>{section?.[1]}</h3><p className="muted">{section?.[2]}</p></div>
                  {returnTo && <Button size="sm" onClick={() => selectSection(returnTo)}>返回{destinations.find(([key]) => key === returnTo)?.[1]}</Button>}
                  {sections.some(([, group]) => [...group.normal, ...group.advanced].some(field => field.canRestore && !data.protected_resets?.includes(field.key))) &&
                    <Button size="sm" type="button" disabled={saving} onClick={() => void perform(() => previewReset('section'))}>恢复本分区普通偏好</Button>}
                </div>
                <section className="cfg-section-body" aria-label={section?.[1]}>
                  <Inline>
                    {selected === 'platforms' && platform.length > 0 && <Button onClick={() => openPlatform?.(platform[0].key)}>QQ 与空间设置</Button>}
                    {editors.filter(editor => editor[0] === selected).map(editor =>
                      <Button key={editor[2]} onClick={() => openEditor?.(editor)}>{editor[1]}</Button>)}
                  </Inline>
                  <div className="cfg-fields">
                    {selected === 'basics' && <div className="qq-setting-row cfg-field">
                      <div className="qq-setting-name">
                        <label htmlFor={fieldId(fontField.key)}>{fontField.title}</label>{' '}
                        <FieldHelp id="config-font-help" title={fontField.title}>{fontField.hint}</FieldHelp>
                        <Badge>立即生效</Badge>
                        <p id="config-font-hint">{fontField.hint}</p>
                        <details className="cfg-tech"><summary aria-label="技术信息" /><code className="mono cfg-path">{fontField.key}</code></details>
                      </div>
                      <div className="qq-setting-control">
                        <Select id={fieldId(fontField.key)} aria-describedby="config-font-hint" value={font}
                          onChange={event => updateFont(event.target.value as 'mixed' | 'pixel' | 'system')}>
                          <option value="pixel">全部像素（默认）</option><option value="mixed">混合</option><option value="system">全部系统</option></Select>
                        <Button type="button" size="sm" aria-label="恢复界面字体默认值" onClick={() => updateFont('pixel', true)}>恢复默认</Button>
                        {previousFont && <Button size="sm" type="button" onClick={() => updateFont(previousFont)}>撤销字体修改</Button>}
                      </div>
                    </div>}
                    {sections.map(([group, { normal, advanced }]) => <section key={group} className="cfg-topic" aria-label={group}>
                      <h4>{group}</h4>
                      {selected === 'body' && <BodyTopic keys={normal.map(field => field.key)} fields={fields}
                        pending={data.pending_runtime ?? {}} roleplay={data.roleplay_mode} locate={locate} />}
                      {group === '网页登录与保护' && <p>按填写值，每个来源 IP 在 {String(value('web.login_window_seconds'))} 秒内登录失败 {String(value('web.login_max_failures'))} 次，锁定 {String(value('web.login_lockout_seconds'))} 秒。成功登录会清空该来源的失败记录。</p>}
                      {group === '器官调用保护' && <p>{value('safety.runaway_guard_enabled')
                        ? `按填写值，每个器官单独限频。连续失败 ${value('safety.max_consecutive_failures')} 次后，该器官暂停 ${value('safety.failure_pause_seconds')} 秒。`
                        : '按填写值，器官和模型测试均不限频，连续失败也不会暂停。月度额度和并发限制仍有效。'}</p>}
                      {group === '模型测试频率' && <p>测试共用独立的每分钟次数，不占用器官的名额，也不会因连续失败暂停。测试仍可能产生费用。</p>}
                      {normal.some(field => field.key === 'speech_rules.groups') && <SpeechPreview fields={fields} draft={draft.values} />}
                      {normal.some(field => field.key === 'chinese_typo.enabled') && <TypoCorrection fields={fields} draft={draft.values} change={updateFields} />}
                      {normal.map(renderFullField)}
                      {advanced.length > 0 && <details className="cfg-advanced">
                        <summary>{advanced.every(field => field.readonly) ? '查看诊断信息' : '高级选项'}（{advanced.length}）</summary>
                        {advanced.some(field => field.readonly) && <p>仅供查看。部署参数请在数据目录的 config/aureus.toml 对应分区修改，保存后重启。</p>}
                        {advanced.map(renderFullField)}
                      </details>}
                    </section>)}
                  </div>
                  {selected === 'basics' && <AppearancePanel />}
                  {selected === 'advanced' && <section className="cfg-topic" aria-label="全站维护">
                    <h4>全站维护</h4>
                    <p>先预览变更范围，再输入当前网页密码。不会重置本机外观。</p>
                    <Inline>
        <Button type="button" disabled={controlsBlocked || !data} onClick={() => void perform(() => previewReset('ordinary'))}>恢复全站普通偏好</Button>
        <Button type="button" variant="danger" disabled={controlsBlocked || !data} onClick={() => void perform(() => previewReset('protected'))}>恢复受保护设置</Button>
                    </Inline>
                  </section>}
                </section>
              </div>
            </Stack>
          </fieldset>
        </ScrollEdge>
      </div> : <div className="qq-settings-workarea">
      <aside className="config-sidebar"><div className="qq-settings-search-area" onKeyDown={searchKeyDown}>
        <label className="qq-settings-search">搜索 QQ 设置<Input ref={searchInput} type="search" disabled={busy} value={search} onChange={event => setSearch(event.target.value)} /></label>
        {search.trim() && <div className="qq-settings-results" aria-label="设置搜索结果" ref={results}>
          <p role="status">{matches.length ? `找到 ${matches.length} 项设置。` : '没有匹配的设置，可清空搜索返回。'}</p>
          {matches.map(match => <Button variant="ghost" data-motion-press="none" type="button" data-result key={match.key} disabled={busy} onClick={() => locate(match)}>{match.title} · {match.path[1]}</Button>)}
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
          {group === 'qzone' ? <QzoneSettingsRows fields={groupFields} render={renderField} />
            : <>
              <div className="qq-settings-grid">{groupFields.filter(field => !scenarioFor(field).advanced).map(renderField)}</div>
              {groupFields.some(field => !field.readonly && scenarioFor(field).advanced) && <details className="cfg-advanced">
                <summary>{title}的高级选项</summary>
                <div className="qq-settings-grid">{groupFields.filter(field => !field.readonly && scenarioFor(field).advanced).map(renderField)}</div>
              </details>}
            </>}
          {groupFields.some(field => field.readonly) && <details className="cfg-advanced">
            <summary>查看{title}的部署信息（只读）</summary>
            <div className="qq-settings-grid">{groupFields.filter(field => field.readonly).map(renderField)}</div>
          </details>}
          {group === 'connection' && <section className="qq-settings-link" aria-label="QQ 账号关联">
            <h3>QQ 账号关联</h3>
            {session.error && <p role="alert">{configError(session.error)}</p>}
            {session.data?.qq_link && !session.error ? <>
              <OwnerVerification challenge={challenge} issue={linkAccount}
                finish={confirm => void perform(() => finishLink(confirm))} />
            </> : !session.isPending && !session.error && <p>当前会话未开放 QQ 账号关联。</p>}
          </section>}
        </section>)}
        </section>}
      </fieldset>
      <footer className="qq-settings-save"><span role="status">{saving ? '正在保存' : '未保存'} {count} 项</span>
        {needsPassword && <label>当前网页密码<Input type="password" required ref={password} autoComplete="current-password" disabled={busy} /></label>}
        <Button type="button" disabled={controlsBlocked || !count} onClick={discard}>放弃修改</Button>
        <Button type="button" disabled={controlsBlocked || !changedFields.length || invalid} onClick={() => save()}>{confirmation ? '核对后保存' : draft.failed ? '重试保存' : '立即保存'}</Button></footer>
      </div>
      </div>}
    </>}
    <div className="config-feedback">
      <p>普通设置自动保存，重启后使用新值。{confirmation && '有需要核对的变更，请确认后保存。'}</p>
      {draft.failed && <p role="alert">{draft.failed}</p>}
      {draft.receipt && !message && <p role="status">{draft.receipt}</p>}
      {draft.undo && <Button size="sm" disabled={controlsBlocked} onClick={undo}>撤销上次修改</Button>}
      {pendingCount > 0 && <p role="status">全站有 {pendingCount} 项已保存的设置与当前运行值不同，重启后生效。</p>}
      {message && <p role="status">{message}</p>}
      {!review && error && <p role="alert">{error}</p>}
    </div>
    {review && data && <ResetPreview data={data} review={review} pending={busy} error={error}
      drafts={[['全站设置', client.getQueryData<Draft>(globalDraft)?.raw ?? {}], ['QQ 设置', client.getQueryData<Draft>(qqDraft)?.raw ?? {}]]}
      onCancel={() => { setReview(undefined); setError('') }} onConfirm={password => void perform(() => confirmRestore(password))} />}
    {reviewEdits && <ConfirmDialog open title={reductions.length ? '缩短数据保留范围' : '核对设置变更'} danger
      message={<>
        <p>仅保存下列修改，重启后生效。启用权限可能扩大可用资料或公开操作的范围。</p>
        {changedFields.map(field => <p key={field.key}>{field.title} · {resetValue(field, field.original)} → {resetValue(field, draft.values[field.key])}。{data?.retention_warnings?.[field.key]}</p>)}
      </>}
      confirmLabel="确认变更并保存" onCancel={() => setReviewEdits(false)} onConfirm={() => save(true)} />}
    <ConfirmDialog
      open={Boolean(restoreTarget)}
      title="恢复默认设置"
      message={restoreTarget && <>
        <p>恢复「{restoreTarget.title}」· {resetValue(restoreTarget, restoreTarget.original)} → {resetValue(restoreTarget, restoreTarget.defaultValue)}。重启后使用恢复值。未保存的该项草稿会被丢弃。</p>
        {data?.retention_warnings?.[restoreTarget.key] && <p>{data.retention_warnings[restoreTarget.key]}</p>}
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
          editor.write(emptyDraft())
          setMessage('已放弃未保存的修改。')
        })
      }}
    />
  </section>
}
