import { SpeechPreview, TypoCorrection } from './speech-preview'
import { FieldHelp } from './field-help'
import { QzoneSettingsRows } from './qzone-settings'
import { OwnerVerification, type Challenge } from './owner-verification'
import { Button, IconButton, Inline, Input, Select } from '../../ui'
import { Icon } from '../../ui/icons/Icon'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'

import { ApiError, apiData, jsonPost } from '../../lib/api'
import { typedGet, typedPost, typedPut } from '../../lib/typed-api'
import { getAuth, requestPasswordChange } from '../../lib/auth'
import { queryKeys, platformStatusRefresh, platformStatusSignal } from '../../lib/query'
import { focusAfterRouteEntrance } from '../../lib/route-focus'
import { runActiveRequest, useInitialReadWait } from '../../lib/wait'
import { applyFont, currentFont } from '../../lib/font'
import { THEME_PACK_QUERY_KEY } from '../../lib/theme-pack'
import { ThemeToggle } from '../../Shell'
import { ConfirmDialog } from '../../ui/ConfirmDialog'
import { accessDenied, challengeKey, changeConfigValue, configError, configReceipt, configFields, configGroups, configKey, configOptions, configSection, fontField } from './config-data'
import type { ConfigData, ConfigField } from './config-data'
import { lowersActiveLimit, memoLimitKey, retentionReduction } from './config-data'
import { CapacityReview, type MemoCapacity, useMemoCapacityStatus } from './memo-capacity'
import { destinations, editors, isPlatformField, scenarioFor, searchDestinations, settingKey, type Editor } from './destinations'
import { AppearancePanel } from './AppearancePanel'
import { ResetPreview, resetValue, type ResetReview } from './reset-preview'
import { draftRoot, editDraft, emptyDraft, globalDraft, invalidateRelated, qqDraft, removeFields, requiresReview,
  refreshCapacity, runtimeEditor, type Draft, type Entry } from './runtime-draft'
import { modelsOptions } from '../models/models-data'
import { fieldId, renderControls } from './settings-controls'
import { SettingsLayout } from './settings-layout'
import { timeZoneKey } from './time-zone-control'
import './settings.css'

export { FieldControl } from './settings-controls'

const consoleTabs = destinations.map(([key, title, description]) => ({ key, title, description: description + '。' }))
const consoleSection = (field: ConfigField) => scenarioFor(field).destination
const platformSection = (field: ConfigField) => field.group

export default function RuntimeSettings({ onBack, focusField, openEditor, openPlatform }: {
  onBack?: () => void; focusField?: string; openEditor?: (editor: Editor) => void; openPlatform?: (key: string) => void
}) {
  const full = onBack === undefined
  const title = full ? '设置' : 'QQ 设置'
  const sectionFor = full ? consoleSection : platformSection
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
  const inventory = useMemo(() => data ? configFields(data) : [], [data])
  const fields = useMemo(() => inventory.filter(field => isPlatformField(field) !== full), [inventory, full])
  const platform = useMemo(() => inventory.filter(isPlatformField), [inventory])
  const qqGroups = useMemo(() => configGroups(platform.map(field => ({ ...field, tab: 'qq' })), 'qq')
    .filter(group => group.key === 'connection' || group.fields.length), [platform])
  const tabs = full ? consoleTabs : qqGroups
  const directTab = tabs.find(tab => tab.key === (!full && focusField === 'qq' ? 'connection' : focusField))
  const [selected, setSelected] = useState(directTab?.key ?? tabs[0].key)
  const [returnTo, setReturnTo] = useState<string>()
  const [located, setLocated] = useState<string>()
  const appliedFocus = useRef<string>(undefined)
  const [font, setFont] = useState(currentFont)
  const [previousFont, setPreviousFont] = useState<ReturnType<typeof currentFont>>()
  const status = useQuery({ ...platformStatusRefresh, queryKey: queryKeys.qqStatus, enabled: !full && !!data,
    queryFn: ({ signal }) => apiData<{ available?: boolean; enabled: boolean; connected: boolean; last_error: string | null }>('/api/qq/status', { signal: platformStatusSignal(signal) }) })
  const session = useQuery({ queryKey: ['config', 'qq-session'], enabled: !full && !!data,
    queryFn: ({ signal }) => typedGet('/api/status', { signal }) })
  const challenge = useQuery<Challenge | null>({ queryKey: challengeKey, queryFn: () => null, enabled: false, staleTime: Infinity }).data
  const [busy, setBusy] = useState(false)
  const pending = useRef(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [search, setSearch] = useState('')
  const pendingCount = Object.keys(data?.pending_runtime ?? {}).length
  const [review, setReview] = useState<ResetReview>()
  const [reviewEdits, setReviewEdits] = useState<{ capacity?: MemoCapacity }>()
  const [restore, showRestore] = useState<{ field: ConfigField; capacity?: MemoCapacity }>()
  const restoreTarget = restore?.field
  const [cleanup, setCleanup] = useState<MemoCapacity>()
  const reviewingMemos = Boolean(reviewEdits?.capacity || restore?.capacity || review?.memo_capacity || cleanup)
  const memoStatus = useMemoCapacityStatus(Boolean(data && (reviewingMemos ||
    fields.some(field => field.key === memoLimitKey && sectionFor(field) === selected))))
  const lostMemoAccess = reviewingMemos && (accessDenied(memoStatus.error) ||
    (!memoStatus.isFetching && memoStatus.data?.enabled === false))
  const canReview = Boolean(data) && !lostMemoAccess
  useEffect(() => {
    if (!denied && !lostMemoAccess) return
    setReview(undefined)
    setReviewEdits(undefined)
    showRestore(undefined)
    setCleanup(undefined)
    if (lostMemoAccess) setError('当前无法查看备忘录，请重新核对。')
  }, [denied, lostMemoAccess])

  function setRestoreTarget(field: ConfigField) {
    if (!data || draft.pending) { setError('正在保存，请稍后再恢复。'); return }
    if (lowersActiveLimit(field, field.defaultValue, data)) {
      void perform(async () => {
        const currentSession = getAuth()
        const capacity = await typedPost('/api/config/memos/preview', { restore_default: true })
        if (getAuth() === currentSession) showRestore({ field: { ...field, original: capacity.saved_limit }, capacity })
      })
    } else showRestore({ field })
  }
  const [discardConfirm, setDiscardConfirm] = useState(false)
  const password = useRef<HTMLInputElement>(null)
  const resetPassword = useRef<HTMLInputElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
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
  const qqSection = !full && qqGroups.find(tab => tab.key === selected)
  const sections = useMemo(() => {
    if (!full) return []
    const groups = new Map<string, { normal: ConfigField[]; advanced: ConfigField[] }>()
    for (const field of fields) {
      const { destination, group, advanced } = scenarioFor(field)
      if (destination !== selected) continue
      const area = groups.get(group) ?? { normal: [], advanced: [] }
      area[advanced ? 'advanced' : 'normal'].push(field)
      groups.set(group, area)
    }
    return [...groups.entries()]
  }, [fields, selected, full])
  const destination = focusField && (full ? inventory : fields).find(field => field.key === settingKey(focusField))
  const legacySection = full && (focusField === 'qq' ? inventory.find(field => field.key === 'qq.account_id')
    : focusField && inventory.find(field => field.tab === focusField ||
    (focusField === 'qzone' && field.section === 'qzone')))
  const directEditor = full && editors.find(editor => editor[3] && editor[3] === focusField)
  const known = destination || legacySection || directTab || directEditor || (full && focusField === fontField.key)
  useEffect(() => {
    if (!data || !focusField || busy || appliedFocus.current === focusField) return
    appliedFocus.current = focusField
    if (destination) locate(destination)
    else if (directTab) setSelected(directTab.key)
    else if (full && directEditor) openEditor?.(directEditor)
    else if (full && legacySection) locate(legacySection)
    else if (full && focusField === fontField.key) locate(fontField)
  }, [data, full, focusField, destination, directTab, directEditor, legacySection, busy])
  const matches = useMemo(() => searchDestinations(full ? inventory : fields, search, full), [fields, inventory, full, search])
  const count = Object.keys(draft.raw).length
  const editor = runtimeEditor(client, draftKey, fields)
  const reviewing = Boolean(reviewEdits || discardConfirm || restoreTarget || review || cleanup || busy)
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
  const reductions = changedFields.filter(field => data && retentionReduction(field, draft.values[field.key], data))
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
    catch (failure) {
      setCleanup(undefined)
      if (review?.memo_capacity && accessDenied(failure)) setReview(undefined)
      if (failure instanceof ApiError && (failure.detail?.code === 'memo_capacity_review_required'
        || failure.detail?.code === 'memo_cleanup_incomplete')) {
        setReview(undefined)
        refreshCapacity(client)
      }
      setError(configError(failure))
    }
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
    if (confirmation && !confirmed) {
      const limit = changedFields.find(field => lowersActiveLimit(field, draft.values[field.key], data))
      if (limit) {
        void perform(async () => {
          const currentSession = getAuth()
          const capacity = await typedPost('/api/config/memos/preview', { max_items: Number(draft.values[limit.key]) })
          if (getAuth() !== currentSession) return
          if (capacity.target_limit >= capacity.active_limit) {
            refreshCapacity(client)
            setMessage('备忘录上限已变化，请重新核对。')
            return
          }
          setReviewEdits({ capacity })
        })
      } else setReviewEdits({})
      return
    }
    setReviewEdits(undefined)
    setMessage('')
    setError('')
    void editor.save(changedFields.map(field => field.key), takePassword(), reductions.length > 0,
      reviewEdits?.capacity)
  }

  function previewCleanup(field: ConfigField) {
    void perform(async () => {
      const currentSession = getAuth()
      const capacity = await typedPost('/api/config/memos/preview', { max_items: Number(field.original) })
      if (getAuth() !== currentSession) return
      if (capacity.saved_limit !== capacity.target_limit || capacity.active_limit !== capacity.target_limit
        || !capacity.candidates.length) {
        refreshCapacity(client)
        setMessage('备忘录或上限已变化，请重新核对。')
        return
      }
      setCleanup(capacity)
    })
  }

  async function confirmCleanup() {
    if (!cleanup) return
    const currentSession = getAuth()
    const result = await typedPut('/api/config', {
      changes: { heartbeat: { memos_max_items: cleanup.target_limit } },
      expected: { [memoLimitKey]: cleanup.saved_limit },
      memo_capacity_snapshot: cleanup.snapshot,
    })
    if (getAuth() !== currentSession) return
    setCleanup(undefined)
    const latest = editor.read()
    if (latest?.failed && !Object.keys(latest.raw).length) editor.write({ ...latest, failed: undefined })
    refreshCapacity(client)
    setMessage(configReceipt('已清理备忘录', false, result.restart_required, result.memos_removed))
  }

  async function restoreField(field: ConfigField, confirmation?: string) {
    if (!data) return
    const currentSession = getAuth()
    const result = await typedPost('/api/config/restore-default',
      { field: field.key, expected: { [field.key]: field.original }, password: confirmation,
        memo_capacity_snapshot: restore?.capacity?.snapshot })
    if (getAuth() !== currentSession) return
    client.setQueryData<ConfigData>(configKey, current => current && { ...current,
      config: changeConfigValue(current.config, field, result.value) })
    const next = removeFields(editor.read() ?? draft, [field.key])
    editor.write({ ...next, receipt: undefined, failed: undefined, undo: result.changed
      ? { previous: { [field.key]: field.original }, saved: { [field.key]: result.value } } : next.undo })
    invalidateRelated(client)
    if (field.key === memoLimitKey) void client.invalidateQueries({ queryKey: queryKeys.monitor })
    setMessage(configReceipt('已恢复默认', result.changed, result.restart_required, result.memos_removed))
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
    const result = await typedPost('/api/config/restore-defaults', { ...review.scope, snapshot: review.snapshot, password,
      memo_capacity_snapshot: review.memo_capacity?.snapshot })
    if (getAuth() !== currentSession) return
    await client.cancelQueries({ queryKey: configKey, exact: true })
    if (getAuth() !== currentSession) return
    client.setQueryData(configKey, { ...data, config: result.config })
    invalidateRelated(client)
    if (result.memos_removed != null) void client.invalidateQueries({ queryKey: queryKeys.monitor })
    setMessage(configReceipt('已恢复核对过的设置', result.changed.length > 0, result.restart_required, result.memos_removed))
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
    const next = field ? sectionFor(field) : 'basics'
    if (search.trim() && selected !== next) setReturnTo(selected)
    setSelected(next)
    setLocated(match.key)
    setSearch('')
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
  // Cached models can precede the child controls registering their first reads.
  const routeReady = full && data !== undefined && query.isSuccess && models.isSuccess
    && client.getQueryState(timeZoneKey)?.status === 'success'
    && client.getQueryState(THEME_PACK_QUERY_KEY)?.status === 'success'
  const renderField = renderControls({
    data, fields, draft, updateField, updateFields, discardField, setRestoreTarget, previewCleanup, memoStatus,
    locate, models: models.isError ? undefined : models.data,
  })

  const draftCounts = useMemo(() => {
    const counts = new Map<string, number>()
    for (const field of fields) {
      const tab = sectionFor(field)
      if (field.key in draft.raw) counts.set(tab, (counts.get(tab) ?? 0) + 1)
    }
    return counts
  }, [fields, draft.raw, sectionFor])

  return <section className="inbox-qq-settings full-config-settings" aria-labelledby="inbox-qq-settings-title"
    data-route-ready={routeReady ? '' : undefined}>
    <div className="page-head full-config-head-row ui-header-stitch">
      <div><h1 id="inbox-qq-settings-title" tabIndex={-1} ref={heading}>{title}</h1></div>
      <Inline className="config-toolbar config-head-actions">
        {full ? <>
          <ThemeToggle />
          <Button disabled={busy} onClick={requestPasswordChange}><Icon name="password" />修改密码</Button>
        </> : <Button onClick={onBack} disabled={busy}><Icon name="home" />返回平台桌面</Button>}
        <IconButton icon="folder" label="打开配置文件夹" disabled={busy} onClick={() => void perform(async () => {
          await apiData('/api/open-config-folder', { method: 'POST' }); setMessage('已打开配置文件夹。')
        })} />
        <Button disabled={controlsBlocked || (!count && !invalid)} onClick={discard}><Icon name="close" />放弃修改</Button>
        <Button variant="primary" disabled={controlsBlocked || !changedFields.length || invalid} onClick={() => save()}>
          <Icon name={confirmation ? 'eye' : draft.failed ? 'refresh' : 'check'} />{confirmation ? '核对后保存' : draft.failed ? '重试保存' : '立即保存'}
        </Button>
      </Inline>
      <span className="config-draft-status" role="status">{saving ? '正在保存' : '未保存'} {count} 项</span>
    </div>
    {focusField && !known && data && <p role="status">未找到此设置，请使用设置名称或关键词搜索。</p>}
    {query.isPending && <p role="status">正在读取设置…</p>}
    {query.error && <div role="alert">{configError(query.error)} <Button type="button" disabled={busy || query.isFetching} onClick={() => void runActiveRequest(() => query.refetch())}>重试读取设置</Button></div>}
    {data && <>
      {!data.exists && <p role="status">配置文件尚未生成；下列为服务端当前生效的配置默认值。</p>}
      <SettingsLayout tabs={tabs} selected={selected} selectSection={selectSection} draftCounts={draftCounts}
        searchLabel={full ? '搜索设置' : '搜索 QQ 设置'} search={search} setSearch={setSearch} matches={matches}
        locate={locate} busy={busy}
        notice={needsPassword && <div className="banner config-toolbar">
          你改动了「安全」或「网页」里的项，要输入当前密码：
          <label className="config-password-field"><span className="config-password-label">当前网页密码</span><Input ref={password} required type="password" aria-label="当前网页密码"
            placeholder="当前密码" autoComplete="current-password" disabled={busy} /></label>
        </div>}
        sectionActions={<>
          {returnTo && <Button size="sm" onClick={() => selectSection(returnTo)}>返回{tabs.find(tab => tab.key === returnTo)?.title}</Button>}
          {full && sections.some(([, group]) => [...group.normal, ...group.advanced].some(field => field.canRestore && !data.protected_resets?.includes(field.key))) &&
            <Button size="sm" type="button" disabled={saving} onClick={() => void perform(() => previewReset('section'))}><Icon name="refresh" />恢复本分区普通偏好</Button>}
        </>}>
        {full && <Inline>
          {selected === 'platforms' && platform.length > 0 && <Button onClick={() => openPlatform?.('qq')}><Icon name="inbox" />QQ 与空间设置</Button>}
          {editors.filter(editor => editor[0] === selected).map(editor =>
            <Button key={editor[2]} onClick={() => openEditor?.(editor)}>{editor[1]}</Button>)}
        </Inline>}
        <div className="cfg-fields">
          {qqSection && <>
            {selected === 'connection' && <section className="cfg-topic" aria-label="QQ 通道状态"><h4>通道状态</h4>
              <p>配置开关：{qqConfig?.enabled ? '已开启' : '未开启'} · 连接状态：{status.data && status.data.available !== false && !status.error
                ? status.data.connected ? '已连接' : status.data.enabled ? '未连接' : '未开启' : '未提供实时信息'}</p>
              <p>机器人账号：{qqConfig?.account_id ? `••••${String(qqConfig.account_id).slice(-4)}` : '未配置'} · 配置允许群：
                {qqConfig?.allowed_group_id ? `••••${String(qqConfig.allowed_group_id).slice(-4)}` : '未限定群号'}</p>
              {status.data?.last_error && !status.error && <p>最近错误：{status.data.last_error}</p>}
              {status.error && <p role="alert">{configError(status.error)}</p>}
            </section>}
            {selected === 'qzone' ? <QzoneSettingsRows fields={qqSection.fields} render={renderField} /> : <>
              {qqSection.fields.filter(field => !scenarioFor(field).advanced).map(renderField)}
              {qqSection.fields.some(field => !field.readonly && scenarioFor(field).advanced) && <details className="cfg-advanced">
                <summary>{qqSection.title}的高级选项</summary>
                {qqSection.fields.filter(field => !field.readonly && scenarioFor(field).advanced).map(renderField)}
              </details>}
              {qqSection.fields.some(field => field.readonly) && <details className="cfg-advanced">
                <summary>查看{qqSection.title}的部署信息（只读）</summary>
                {qqSection.fields.filter(field => field.readonly).map(renderField)}
              </details>}
            </>}
            {selected === 'connection' && <section className="cfg-topic qq-settings-link" aria-label="QQ 账号关联">
              <h4>QQ 账号关联</h4>
              {session.error && <p role="alert">{configError(session.error)}</p>}
              {session.data?.qq_link && !session.error ? <>
                <OwnerVerification challenge={challenge} issue={linkAccount}
                  finish={confirm => void perform(() => finishLink(confirm))} />
              </> : !session.isPending && !session.error && <p>当前会话未开放 QQ 账号关联。</p>}
            </section>}
          </>}
          {full && selected === 'basics' && <div className="qq-setting-row cfg-field">
            <div className="qq-setting-name">
              <FieldHelp id="config-font-help" title={fontField.title}>
                <span id="config-font-hint">{fontField.hint}</span>
                <span className="cfg-tech"><code className="mono cfg-path">{fontField.key}</code></span>
              </FieldHelp>
            </div>
            <div className="qq-setting-control">
              <Select id={fieldId(fontField.key)} aria-label={fontField.title} aria-describedby="config-font-hint" value={font}
                onChange={event => updateFont(event.target.value as 'mixed' | 'pixel' | 'system')}>
                <option value="pixel">全部像素（默认）</option><option value="mixed">混合</option><option value="system">全部系统</option></Select>
              <IconButton size="sm" className="qq-setting-restore" icon="refresh" label="恢复界面字体默认值" onClick={() => updateFont('pixel', true)} />
              {previousFont && <Button size="sm" type="button" onClick={() => updateFont(previousFont)}>撤销字体修改</Button>}
            </div>
          </div>}
          {sections.map(([group, { normal, advanced }]) => <section key={group} className="cfg-topic" aria-label={group}>
            <h4>{group === '网页登录与保护' ? <FieldHelp id="login-help" title={group}>
              按填写值，每个来源 IP 在 {String(value('web.login_window_seconds'))} 秒内登录失败 {String(value('web.login_max_failures'))} 次，锁定 {String(value('web.login_lockout_seconds'))} 秒。成功登录会清空该来源的失败记录。
            </FieldHelp> : group === '器官调用保护' ? <FieldHelp id="guard-help" title={group}>{value('safety.runaway_guard_enabled')
              ? `按填写值，每个器官单独限频。连续失败 ${value('safety.max_consecutive_failures')} 次后，该器官暂停 ${value('safety.failure_pause_seconds')} 秒。`
              : '按填写值，器官和模型测试均不限频，连续失败也不会暂停。月度额度和并发限制仍有效。'}</FieldHelp>
              : group === '模型测试频率' ? <FieldHelp id="test-help" title={group}>测试共用独立的每分钟次数，不占用器官的名额，也不会因连续失败暂停。测试仍可能产生费用。</FieldHelp> : group}</h4>
            {normal.some(field => field.key === 'speech_rules.groups') && <SpeechPreview fields={fields} draft={draft.values} />}
            {normal.some(field => field.key === 'chinese_typo.enabled') && <TypoCorrection fields={fields} draft={draft.values} change={updateFields} />}
            {normal.map(renderField)}
            {advanced.length > 0 && <details className="cfg-advanced">
              <summary>{advanced.every(field => field.readonly) ? '查看诊断信息' : '高级选项'}（{advanced.length}）</summary>
              {advanced.map(renderField)}
            </details>}
          </section>)}
        </div>
        {full && selected === 'basics' && <AppearancePanel />}
        {full && selected === 'advanced' && <section className="cfg-topic" aria-label="全站维护">
          <h4><FieldHelp id="restore-help" title="全站维护">先预览变更范围，再输入当前网页密码。不会重置本机外观。</FieldHelp></h4>
          <Inline>
            <Button type="button" disabled={controlsBlocked || !data} onClick={() => void perform(() => previewReset('ordinary'))}>恢复全站普通偏好</Button>
            <Button type="button" variant="danger" disabled={controlsBlocked || !data} onClick={() => void perform(() => previewReset('protected'))}>恢复受保护设置</Button>
          </Inline>
        </section>}
      </SettingsLayout>
    </>}
    <div className="config-feedback">
      {invalid && fields.filter(field => draft.errors[field.key] && sectionFor(field) !== selected).map(field =>
        <p key={field.key} role="alert">
          <Button size="sm" disabled={busy} onClick={() => locate(field)}><Icon name="warning" />{field.title}</Button> {draft.errors[field.key]}
        </p>)}
      {confirmation && <p>有需要核对的变更，请确认后保存。</p>}
      {draft.failed && <p role="alert">{draft.failed}</p>}
      {draft.receipt && !message && <p role="status">{draft.receipt}</p>}
      {draft.undo && <Button size="sm" disabled={controlsBlocked} onClick={undo}>撤销上次修改</Button>}
      {pendingCount > 0 && <p role="status">全站有 {pendingCount} 项已保存的设置与当前运行值不同，重启后生效。</p>}
      {message && <p role="status">{message}</p>}
      {!review && error && <p role="alert">{error}</p>}
    </div>
    {review && data && canReview && <ResetPreview data={data} review={review} pending={busy} error={error}
      drafts={[['全站设置', client.getQueryData<Draft>(globalDraft)?.raw ?? {}], ['QQ 设置', client.getQueryData<Draft>(qqDraft)?.raw ?? {}]]}
      onCancel={() => { setReview(undefined); setError('') }} onConfirm={password => void perform(() => confirmRestore(password))} />}
    {cleanup && canReview && <ConfirmDialog open title="清理超额备忘录" danger pending={busy}
      message={<CapacityReview preview={cleanup} />} confirmLabel="确认删除清单中的备忘录"
      onCancel={() => setCleanup(undefined)} onConfirm={() => perform(confirmCleanup)} />}
    {reviewEdits && canReview && <ConfirmDialog open title={reductions.length ? '缩短数据保留范围' : '核对设置变更'} danger
      message={<>
        <p>仅保存下列修改。{changedFields.some(field => field.key === memoLimitKey) && '备忘录上限立即生效。'}
          {changedFields.some(field => field.key !== memoLimitKey) && '其他设置重启后生效。启用权限可能扩大可用资料或公开操作的范围。'}</p>
        {changedFields.map(field => {
          const before = field.key === memoLimitKey && reviewEdits.capacity ? reviewEdits.capacity.saved_limit : field.original
          return <p key={field.key}>{field.title} · {resetValue(field, before)} → {resetValue(field, draft.values[field.key])}。{data?.retention_warnings?.[field.key]}</p>
        })}
        {reviewEdits.capacity && <CapacityReview preview={reviewEdits.capacity} />}
      </>}
      confirmLabel="确认变更并保存" onCancel={() => setReviewEdits(undefined)} onConfirm={() => save(true)} />}
    <ConfirmDialog
      open={Boolean(restoreTarget && canReview)}
      title="恢复默认设置"
      message={restoreTarget && canReview && <>
        <p>恢复「{restoreTarget.title}」· {resetValue(restoreTarget, restoreTarget.original)} → {resetValue(restoreTarget, restoreTarget.defaultValue)}。{restoreTarget.key === memoLimitKey ? '保存后立即生效。' : '重启后使用恢复值。'}未保存的该项草稿会被丢弃。</p>
        {data?.retention_warnings?.[restoreTarget.key] && <p>{data.retention_warnings[restoreTarget.key]}</p>}
        {restore?.capacity && <CapacityReview preview={restore.capacity} />}
        {protectedReset && <label>当前网页密码<Input ref={resetPassword} required type="password" autoComplete="current-password" disabled={busy} /></label>}
      </>}
      confirmLabel="确认恢复"
      cancelLabel="取消"
      danger
      pending={busy}
      onCancel={() => showRestore(undefined)}
      onConfirm={() => {
        const target = restoreTarget
        if (protectedReset && !resetPassword.current?.reportValidity()) return
        const confirmation = protectedReset ? resetPassword.current?.value : undefined
        if (resetPassword.current) resetPassword.current.value = ''
        showRestore(undefined)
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
