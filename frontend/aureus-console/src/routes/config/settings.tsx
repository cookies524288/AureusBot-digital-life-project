import { TypoCorrection } from './typo-correction'
import { QzoneSettingsRows } from './qzone-settings'
import { OwnerVerification, type Challenge } from './owner-verification'
import { LoadingDots, Button, CardHeading, ConfirmDialog, Disclosure, Facts, Field, FieldHelp, IconButton, Inline,
  Input, Select, SettingsLayout, SettingsPage, Stack, Text } from '../../ui'
import { ParameterName, SettingRow, focusSetting } from '../../ui/Editing'
import { Icon } from '../../ui/icons/Icon'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'

import { ApiError, apiData, jsonPost } from '../../lib/api'
import { typedGet, typedPost, typedPut } from '../../lib/typed-api'
import { getAuth, requestPasswordChange } from '../../lib/auth'
import { queryKeys, platformStatusRefresh, platformStatusSignal } from '../../lib/query'
import { focusAfterRouteEntrance } from '../../lib/route-focus'
import { runActiveRequest } from '../../lib/wait'
import { applyFont, currentFont } from '../../lib/font'
import { ThemeToggle } from '../../Shell'
import { accessDenied, challengeKey, changeConfigValue, configError, configReceipt, configFields, configGroups, configKey, configOptions, configSection, fontField } from './config-data'
import type { ConfigData, ConfigField } from './config-data'
import { changeEffect, lowersActiveLimit, memoLimitKey, retentionReduction, runningValue } from './config-data'
import { CapacityReview, type MemoCapacity, useMemoCapacityStatus } from './memo-capacity'
import { destinations, editors, isPlatformField, scenarioFor, searchDestinations, settingKey, type Editor } from './destinations'
import { AppearancePanel } from './AppearancePanel'
import { ResetPreview, resetValue, type ResetReview } from './reset-preview'
import { draftRoot, editDraft, emptyDraft, globalDraft, invalidateRelated, qqDraft, removeFields, requiresReview,
  refreshCapacity, runtimeEditor, savedConfig, type Draft, type Entry } from './runtime-draft'
import { modelsOptions } from '../models/models-data'
import { fieldId, renderControls } from './settings-controls'

export { FieldControl } from './settings-controls'

const consoleTabs = destinations.map(([key, title, description]) => ({ key, title, description: description + '。' }))
const consoleSection = (field: ConfigField) => scenarioFor(field).destination
const platformSection = (field: ConfigField) => field.group

export default function RuntimeSettings({ onBack, focusField, openEditor, openPlatform, openGallery, gallery }: {
  onBack?: () => void; focusField?: string; openEditor?: (editor: Editor) => void; openPlatform?: (key: string) => void
  openGallery?: () => void; gallery?: ReactNode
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
  const galleryEntry = useRef<HTMLButtonElement>(null)
  const showingGallery = Boolean(full && data && gallery)
  const wasInGallery = useRef(false)
  useEffect(() => {
    const returning = wasInGallery.current
    wasInGallery.current = showingGallery
    if (showingGallery) {
      setSelected('basics')
      return
    }
    // 刷新预览后返回时，旧地址的字段定位已经用过，优先回到预览入口。
    if (returning) appliedFocus.current = focusField
    const target = returning && galleryEntry.current ? galleryEntry.current : heading.current
    if (target) return focusAfterRouteEntrance(target)
  }, [showingGallery])
  useEffect(() => {
    if (!located || showingGallery) return
    const target = document.getElementById(fieldId(located))
    if (!target) {
      setLocated(undefined)
      return
    }
    const advanced = target.closest('details')
    if (advanced) advanced.open = true
    return focusAfterRouteEntrance(target, element => {
      focusSetting(element)
      setLocated(undefined)
    })
  }, [located, selected, showingGallery])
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
  const controlsBlocked = !data || busy || saving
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
    client.setQueryData<ConfigData>(configKey, current => current && savedConfig(current,
      changeConfigValue(current.config, field, result.value), [field], { ...result, changed: result.changed ? [field.key] : [] }))
    const next = removeFields(editor.read() ?? draft, [field.key])
    editor.write({ ...next, receipt: undefined, failed: undefined, undo: result.changed
      ? { previous: { [field.key]: field.original }, saved: { [field.key]: result.value } } : next.undo })
    invalidateRelated(client, [field.key])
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
    client.setQueryData(configKey, savedConfig(data, result.config, inventory, result))
    invalidateRelated(client, result.changed)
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
    setMessage('account_id' in result ? `QQ ${result.account_id} 已获维护员权限` : '验证码已撤销。')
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
  }

  const models = useQuery({ ...modelsOptions, enabled: Boolean(data) && full, staleTime: 30_000 })
  const renderField = renderControls({
    data, fields, draft, updateField, updateFields, setRestoreTarget, previewCleanup, memoStatus,
    models: models.isError ? undefined : models.data,
  })

  const draftCounts = useMemo(() => {
    const counts = new Map<string, number>()
    for (const field of fields) {
      const tab = sectionFor(field)
      if (field.key in draft.raw) counts.set(tab, (counts.get(tab) ?? 0) + 1)
    }
    return counts
  }, [fields, draft.raw, sectionFor])

  const section = tabs.find(tab => tab.key === selected)
  const folderButton = <IconButton icon="folder" label="打开配置文件夹" disabled={busy} onClick={() => void perform(async () => {
    await apiData('/api/open-config-folder', { method: 'POST' }); setMessage('已打开配置文件夹。')
  })} />
  const discardButton = <IconButton icon="close" label="放弃修改" disabled={controlsBlocked || (!count && !invalid)} onClick={discard} />
  const saveButton = <IconButton icon={confirmation ? 'eye' : draft.failed ? 'refresh' : 'save'}
    label={confirmation ? '核对后保存' : draft.failed ? '重试保存' : '立即保存'}
    variant="primary" disabled={controlsBlocked || !changedFields.length || invalid} onClick={() => save()} />
  return <SettingsPage workbench title={title} headingId="inbox-qq-settings-title" headingRef={heading}
    subpage={showingGallery && gallery}
    draftStatus={`${saving ? '正在保存' : '未保存'} ${count} 项`}
    actions={full ? <>
      <Inline gap="xs" role="group" aria-label="常用操作">
        <ThemeToggle />
        <IconButton icon="password" label="修改密码" disabled={busy} onClick={requestPasswordChange} />
        {folderButton}
      </Inline>
      <Inline gap="xs" role="group" aria-label="保存操作">
        {discardButton}{saveButton}
      </Inline>
    </> : <Inline gap="xs" role="group" aria-label="QQ 设置操作" data-qq-actions="">
      {saveButton}{discardButton}{folderButton}
      <IconButton icon="home" label="返回平台桌面" onClick={onBack} disabled={busy} />
    </Inline>}
    feedback={<>
      {needsPassword && <Input ref={password} required type="password" aria-label="当前网页密码"
        placeholder="保存前请输入当前网页密码" autoComplete="current-password" disabled={busy} />}
      {query.error && <Text role="alert">{configError(query.error)} <IconButton icon="refresh" label="重试读取设置" type="button"
        disabled={busy || query.isFetching}
        onClick={() => void runActiveRequest(() => query.refetch())} /></Text>}
      {!review && error && <Text role="alert">{error}</Text>}
      {invalid && fields.filter(field => draft.errors[field.key] && sectionFor(field) !== selected).map(field =>
        <Text key={field.key} role="alert">
          <Button size="sm" disabled={busy} onClick={() => locate(field)}><Icon name="warning" />{field.title}</Button> {draft.errors[field.key]}
        </Text>)}
      {draft.failed && <Text role="alert">{draft.failed}</Text>}
      {draft.undo && <IconButton icon="undo" label="撤销上次修改" size="sm" disabled={controlsBlocked} onClick={undo} />}
      {(message || draft.receipt) && <Text role="status">{message || draft.receipt}</Text>}
      {confirmation && <Text>保存前请核对变更。</Text>}
      {pendingCount > 0 && <Text role="status">{pendingCount} 项设置将在重启后生效。</Text>}
      {focusField && !known && data && <Text role="status">未找到此设置，请搜索名称或关键词。</Text>}
      {data && !data.exists && <Text role="status">尚无配置文件，当前使用默认值。</Text>}
    </>}>
    {!denied && <SettingsLayout idPrefix="cf" tabs={tabs} selected={selected} selectSection={selectSection} draftCounts={draftCounts}
        sectionTitle={<FieldHelp id="config-section-help" title={section?.title ?? '设置'}>
          <Disclosure summary="保存与生效">
            <Text>普通设置自动保存，生效时间见各项说明。</Text>
            {!full && (selected === 'connection' || selected === 'advanced') &&
              <Text>令牌在本机密钥库维护。</Text>}
          </Disclosure>
        </FieldHelp>}
        searchLabel={full ? '搜索设置' : '搜索 QQ 设置'} search={search} setSearch={setSearch} matches={matches}
        locate={locate} busy={!data || busy}
        sectionActions={<Inline justify="end">
          {returnTo && <IconButton icon="chevronLeft" label={`返回${tabs.find(tab => tab.key === returnTo)?.title}`} size="sm"
            onClick={() => selectSection(returnTo)} />}
          {full && data && sections.some(([, group]) => [...group.normal, ...group.advanced].some(field => field.canRestore && !data.protected_resets?.includes(field.key))) &&
            <IconButton icon="reset" label="恢复本分区普通偏好" size="sm" type="button" disabled={saving}
              onClick={() => void perform(() => previewReset('section'))} />}
          {full && selected === 'platforms' && platform.length > 0 && <IconButton icon="settings" label="QQ 与空间设置"
            onClick={() => openPlatform?.('qq')} />}
          {full && editors.filter(editor => editor[0] === selected).map(editor =>
            <Button key={editor[2]} onClick={() => openEditor?.(editor)}>{editor[1]}</Button>)}
        </Inline>}>
        {query.isPending && <LoadingDots label="正在读取设置…" />}
        {data && <Stack>
          {qqSection && <>
            {selected === 'connection' && <Stack role="region" aria-label="QQ 通道状态">
              <CardHeading level={4} title="通道状态" />
              <Facts items={[
                { label: '配置开关', value: qqConfig?.enabled ? '已开启' : '未开启' },
                { label: '连接状态', value: status.isPending ? <LoadingDots label="正在读取连接状态…" inline /> : status.data && status.data.available !== false && !status.error
                  ? status.data.connected ? '已连接' : status.data.enabled ? '未连接' : '未开启' : '未提供实时信息' },
                { label: '机器人账号', value: qqConfig?.account_id ? `••••${String(qqConfig.account_id).slice(-4)}` : '未配置' },
                { label: '配置允许群', value: qqConfig?.allowed_group_id ? `••••${String(qqConfig.allowed_group_id).slice(-4)}` : '未限定群号' },
              ]} />
              {status.data?.last_error && !status.error && <Text>最近错误：{status.data.last_error}</Text>}
              {status.error && <Text role="alert">{configError(status.error)}</Text>}
            </Stack>}
            {selected === 'qzone' ? <QzoneSettingsRows fields={qqSection.fields} render={renderField} /> : <>
              {qqSection.fields.filter(field => !scenarioFor(field).advanced).map(renderField)}
              {qqSection.fields.some(field => !field.readonly && scenarioFor(field).advanced) && <Disclosure
                data-advanced-options="" summary={`${qqSection.title}的高级选项`}>
                {qqSection.fields.filter(field => !field.readonly && scenarioFor(field).advanced).map(renderField)}
              </Disclosure>}
              {qqSection.fields.some(field => field.readonly) && <Disclosure summary={`查看${qqSection.title}的部署信息（只读）`}>
                {qqSection.fields.filter(field => field.readonly).map(renderField)}
              </Disclosure>}
            </>}
            {selected === 'connection' && <Stack role="region" aria-label="QQ 账号关联">
              <CardHeading level={4} title="QQ 账号关联" />
              {session.isPending && <LoadingDots label="正在读取账号关联…" />}
              {session.error && <Text role="alert">{configError(session.error)}</Text>}
              {session.data?.qq_link && !session.error ? <>
                <OwnerVerification challenge={challenge} issue={linkAccount}
                  finish={confirm => void perform(() => finishLink(confirm))} />
              </> : !session.isPending && !session.error && <Text>当前会话未开放 QQ 账号关联。</Text>}
            </Stack>}
          </>}
          {full && selected === 'basics' && <SettingRow
            label={<>
              <FieldHelp id="config-font-help" title={fontField.title}>
                <ParameterName name={fontField.key} />
              </FieldHelp>
              <Text id="config-font-hint">{fontField.hint}</Text>
            </>}
            reset={<IconButton size="sm" icon="reset" label="恢复界面字体默认值" onClick={() => updateFont('pixel', true)} />}>
            <Select id={fieldId(fontField.key)} aria-label={fontField.title} aria-describedby="config-font-hint" value={font}
              onChange={event => updateFont(event.target.value as 'mixed' | 'pixel' | 'system')}
              options={[{ value: 'pixel', label: '全部像素（默认）' }, { value: 'mixed', label: '混合' }, { value: 'system', label: '全部系统' }]} />
          </SettingRow>}
          {sections.map(([group, { normal, advanced }]) => {
            const diagnostic = advanced.every(field => field.readonly)
            return <Stack key={group} role="region" aria-label={group}>
              <CardHeading level={4} title={group === '网页登录与保护' ? <FieldHelp id="login-help" title={group}>
                同一来源 IP 在 {String(value('web.login_window_seconds'))} 秒内登录失败 {String(value('web.login_max_failures'))} 次后锁定 {String(value('web.login_lockout_seconds'))} 秒。
              </FieldHelp> : group === '器官调用保护' ? <FieldHelp id="guard-help" title={group}>{value('safety.runaway_guard_enabled')
                ? `每个器官单独限频，连续失败 ${value('safety.max_consecutive_failures')} 次后暂停 ${value('safety.failure_pause_seconds')} 秒。`
                : '关闭限频和失败暂停后，月度额度与并发限制仍然有效。'}</FieldHelp>
                : group === '模型测试频率' ? <FieldHelp id="test-help" title={group}>
                  测试共用独立的每分钟额度，调用模型可能产生费用。
                  <Disclosure summary="测试规则"><Text>测试不占器官额度，也不会因连续失败暂停。</Text></Disclosure>
                </FieldHelp> : group} />
              {normal.some(field => field.key === 'chinese_typo.enabled') && <TypoCorrection fields={fields} draft={draft.values} change={updateFields} />}
              {normal.map(renderField)}
              {advanced.length > 0 && <Disclosure data-advanced-options={diagnostic ? undefined : ''}
                summary={`${diagnostic ? '查看诊断信息' : '高级选项'}（${advanced.length}）`}>
                {advanced.map(renderField)}
              </Disclosure>}
            </Stack>
          })}
        </Stack>}
        {data && full && selected === 'advanced' && <Stack role="region" aria-label="全站维护">
          <CardHeading level={4} title={<FieldHelp id="restore-help" title="全站维护">
            预览后用当前网页密码确认重置，保留本机外观。
          </FieldHelp>} />
          <Inline justify="end">
            <IconButton icon="reset" label="恢复全站普通偏好" type="button" disabled={controlsBlocked}
              onClick={() => void perform(() => previewReset('ordinary'))} />
            <IconButton icon="lock" label="恢复受保护设置" type="button" variant="danger" disabled={controlsBlocked}
              onClick={() => void perform(() => previewReset('protected'))} />
          </Inline>
        </Stack>}
        {data && full && selected === 'basics' && <>
          <AppearancePanel />
          {openGallery && <Inline role="region" aria-label="界面预览">
            <Button ref={galleryEntry} aria-label="部件与动效预览" onClick={openGallery}>
              <Icon name="eye" />部件与动效预览
            </Button>
          </Inline>}
        </>}
      </SettingsLayout>}
    {review && data && canReview && <ResetPreview data={data} review={review} pending={busy} error={error}
      drafts={[['全站设置', client.getQueryData<Draft>(globalDraft)?.raw ?? {}], ['QQ 设置', client.getQueryData<Draft>(qqDraft)?.raw ?? {}]]}
      onCancel={() => { setReview(undefined); setError('') }} onConfirm={password => void perform(() => confirmRestore(password))} />}
    {cleanup && canReview && <ConfirmDialog open title="清理超额备忘录" danger pending={busy}
      message={<CapacityReview preview={cleanup} />} confirmLabel="确认删除清单中的备忘录"
      onCancel={() => setCleanup(undefined)} onConfirm={() => perform(confirmCleanup)} />}
    {reviewEdits && canReview && <ConfirmDialog open title={reductions.length ? '缩短数据保留范围' : '核对设置变更'} danger
      message={<>
        <Text>仅保存下列修改。
          {changedFields.some(field => field.key !== memoLimitKey) && '启用权限可能扩大可用资料或公开操作的范围。'}</Text>
        {changedFields.map(field => {
          const before = field.key === memoLimitKey && reviewEdits.capacity ? reviewEdits.capacity.saved_limit : field.original
          const running = field.key === memoLimitKey && reviewEdits.capacity ? reviewEdits.capacity.active_limit : runningValue(field, data?.pending_runtime)
          return <Stack key={field.key} gap="xs">
            <CardHeading title={field.title} />
            <Text>{resetValue(field, before)} → {resetValue(field, draft.values[field.key])}</Text>
            <Text>{changeEffect(field, draft.values[field.key], running, '保存')}</Text>
            {data?.retention_warnings?.[field.key] && <Text>{data.retention_warnings[field.key]}</Text>}
          </Stack>
        })}
        {reviewEdits.capacity && <CapacityReview preview={reviewEdits.capacity} />}
      </>}
      confirmLabel="确认变更并保存" onCancel={() => setReviewEdits(undefined)} onConfirm={() => save(true)} />}
    <ConfirmDialog
      open={Boolean(restoreTarget && canReview)}
      title="恢复默认设置"
      message={restoreTarget && canReview && <>
        <CardHeading title={restoreTarget.title} />
        <Text>{resetValue(restoreTarget, restoreTarget.original)} → {resetValue(restoreTarget, restoreTarget.defaultValue)}</Text>
        <Text>{changeEffect(restoreTarget, restoreTarget.defaultValue,
          restore?.capacity?.active_limit ?? runningValue(restoreTarget, data?.pending_runtime), '恢复')}。未保存的该项草稿会被丢弃。</Text>
        {data?.retention_warnings?.[restoreTarget.key] && <Text>{data.retention_warnings[restoreTarget.key]}</Text>}
        {restore?.capacity && <CapacityReview preview={restore.capacity} />}
        {protectedReset && <Field label="当前网页密码"><Input ref={resetPassword} required type="password" autoComplete="current-password" disabled={busy} /></Field>}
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
  </SettingsPage>
}
