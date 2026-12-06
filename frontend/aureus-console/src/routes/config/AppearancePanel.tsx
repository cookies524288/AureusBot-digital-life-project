import { useId, useState, useSyncExternalStore, type FormEvent } from 'react'
import { useQuery } from '@tanstack/react-query'

import { api, apiData, apiFailure, jsonPost } from '../../lib/api'
import { applyDensity, currentDensity, densityLabels, subscribeDensity, type Density } from '../../lib/density'
import { currentTheme } from '../../lib/theme'
import {
  applyActiveThemePack, BUILTIN_THEME_PACK, refreshThemePack, THEME_PACK_API, THEME_PACK_QUERY_KEY, themePackMessage, useThemePackState,
  type ActiveThemePack, type ThemePack,
} from '../../lib/theme-pack'
import { Button, ButtonGroup, ConfirmDialog, Field, FilePicker, FormRow, NoticeSurface, Select } from '../../ui'
import { DesignGallery } from '../../ui/gallery/DesignGallery'

interface ThemePackCatalog {
  active_id: string
  packs: ThemePack[]
  invalid_packs: { id: string; directory: string; errors: string[] }[]
}

export function AppearancePanel() {
  const densityId = useId()
  const density = useSyncExternalStore(subscribeDensity, currentDensity, currentDensity)
  const state = useThemePackState()
  const catalog = useQuery({
    queryKey: THEME_PACK_QUERY_KEY,
    queryFn: ({ signal }) => apiData<ThemePackCatalog>(THEME_PACK_API, { signal }),
  })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string>()
  const [confirmation, setConfirmation] = useState<{ file: File } | { pack: ThemePack }>()
  const activeId = state.active?.active_id ?? catalog.data?.active_id ?? BUILTIN_THEME_PACK
  const selected = catalog.data?.packs.find(pack => pack.id === activeId)
  const message = themePackMessage(state)

  async function perform(action: () => Promise<void>) {
    setBusy(true)
    setError(undefined)
    try { await action() }
    catch (failure) { setError(failure instanceof Error ? failure.message : String(failure)) }
    finally { setBusy(false) }
  }

  async function selectPack(id: string) {
    const active = await apiData<ActiveThemePack>(`${THEME_PACK_API}/active`, {
      ...jsonPost({ pack_id: id }), method: 'PUT',
    })
    await applyActiveThemePack(active)
    await catalog.refetch({ throwOnError: true })
  }

  async function importPack(file: File, overwrite = false) {
    const body = new FormData()
    body.set('file', file)
    if (overwrite) body.set('overwrite', 'true')
    const response = await api<ThemePack | { detail: string[] }>(`${THEME_PACK_API}/import`, { method: 'POST', body })
    if (response.status === 409 && !overwrite) { setConfirmation({ file }); return }
    if (response.status === 422 && response.data && 'detail' in response.data && Array.isArray(response.data.detail)) {
      throw new Error(response.data.detail.join('；'))
    }
    if (!response.ok) throw apiFailure(response)
    await refreshThemePack()
    await catalog.refetch({ throwOnError: true })
  }

  function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const file = new FormData(event.currentTarget).get('file')
    if (!(file instanceof File) || !file.name) return
    event.currentTarget.reset()
    void perform(() => importPack(file))
  }

  async function confirmAction() {
    const action = confirmation
    setConfirmation(undefined)
    if (!action) return
    await perform(async () => {
      if ('file' in action) { await importPack(action.file, true); return }
      const response = await api(`${THEME_PACK_API}/${encodeURIComponent(action.pack.id)}`, { method: 'DELETE' })
      if (!response.ok) throw apiFailure(response)
      await refreshThemePack()
      await catalog.refetch({ throwOnError: true })
    })
  }

  return <section className="cfg-appearance" aria-label="外观与材质">
    <h4>外观与材质</h4>
    <FormRow label="排版密度" htmlFor={densityId} description="调整页面、卡片与条目的留白。">
      <Select id={densityId} value={density} onChange={event => applyDensity(event.currentTarget.value as Density)}>
        {Object.entries(densityLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </Select>
    </FormRow>
    {message && <NoticeSurface tone="warn">{message}</NoticeSurface>}
    {error && <NoticeSurface tone="danger">{error}</NoticeSurface>}
    {catalog.isPending && <p role="status">正在读取材质包…</p>}
    {catalog.error && <NoticeSurface tone="danger">
      {catalog.error.message}<Button onClick={() => void catalog.refetch()}>重试读取材质包</Button>
    </NoticeSurface>}
    {catalog.data && <>
      <Field label="控制台材质包"><Select value={selected?.id ?? ''} disabled={busy}
        onChange={event => { const id = event.currentTarget.value; void perform(() => selectPack(id)) }}>
        {!selected && <option value="" disabled>当前包不可用</option>}
        {catalog.data.packs.map(pack => <option key={pack.id} value={pack.id}>{pack.name}</option>)}
      </Select></Field>
      {selected?.description && <p>{selected.description}</p>}
      <ButtonGroup aria-label="管理当前材质包">
        <Button disabled={busy || activeId === BUILTIN_THEME_PACK} onClick={() => void perform(() => selectPack(BUILTIN_THEME_PACK))}>恢复默认材质</Button>
      </ButtonGroup>
      {catalog.data.packs.some(pack => pack.id !== BUILTIN_THEME_PACK) && <ul className="cfg-theme-list" aria-label="已安装材质包">
        {catalog.data.packs.filter(pack => pack.id !== BUILTIN_THEME_PACK).map(pack => <li key={pack.id}>
          <span>{pack.name}　{pack.version}</span>
          <Button size="sm" variant="danger" disabled={busy} aria-label={`删除材质包 ${pack.name}`} onClick={() => setConfirmation({ pack })}>删除</Button>
        </li>)}
      </ul>}
      {catalog.data.invalid_packs.map(pack => <NoticeSurface key={pack.directory} tone="danger">
        <strong>{pack.directory} 无法使用</strong><ul>{pack.errors.map((reason, index) => <li key={index}>{reason}</li>)}</ul>
      </NoticeSurface>)}
    </>}
    <form className="cfg-theme-upload" onSubmit={upload}>
      <Field label="材质包 ZIP 文件"><FilePicker name="file" accept=".zip,application/zip" required disabled={busy} /></Field>
      <Button type="submit" disabled={busy}>安装材质包</Button>
      <a className="ui-btn" href={`${THEME_PACK_API}/template.zip`} download>下载默认模板</a>
    </form>
    <DesignGallery initialTheme={currentTheme()} inheritTheme />
    <ConfirmDialog open={Boolean(confirmation)} danger title={confirmation && 'file' in confirmation ? '覆盖已安装的材质包' : '删除材质包'}
      message={confirmation && ('file' in confirmation ? `安装「${confirmation.file.name}」并覆盖已安装的同名材质包？`
        : `删除「${confirmation.pack.name}」？如果它正在使用，控制台会切回默认材质。`)}
      confirmLabel={confirmation && 'file' in confirmation ? '确认覆盖' : '确认删除'}
      onCancel={() => setConfirmation(undefined)} onConfirm={confirmAction} />
  </section>
}
