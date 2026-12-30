import { lazy, useId, useState, useSyncExternalStore, type FormEvent } from 'react'
import { useQuery } from '@tanstack/react-query'

import { apiFailure } from '../../lib/api'
import { applyDensity, currentDensity, densityLabels, subscribeDensity, type Density } from '../../lib/density'
import { currentTheme } from '../../lib/theme'
import {
  applyActiveThemePack, BUILTIN_THEME_PACK, deleteThemePack, importThemePack, readThemePacks, refreshThemePack,
  selectThemePack, THEME_PACK_API, THEME_PACK_QUERY_KEY, useThemePackState, type ThemePack,
} from '../../lib/theme-pack'
import { LoadingDots, Badge, CardHeading, ConfirmDialog, Disclosure, DownloadButton, Field, FieldHelp,
  FilePicker, IconButton, Inline, ListRow, NoticeSurface, RecordList, RegionFeedback, Select, Stack,
  Text } from '../../ui'
import { EditForm, FieldHeading, SettingRow } from '../../ui/Editing'
import { DesignGallery } from '../../ui/gallery/DesignGallery'

const PluginExamples = lazy(() => import('../../plugins/gallery/PluginExamples').then(module => ({ default: module.PluginExamples })))

export function AppearancePanel() {
  const densityId = useId()
  const [previousDensity, setPreviousDensity] = useState<Density>()
  const [previousPack, setPreviousPack] = useState<string>()
  const density = useSyncExternalStore(subscribeDensity, currentDensity, currentDensity)
  const state = useThemePackState()
  const catalog = useQuery({
    queryKey: THEME_PACK_QUERY_KEY,
    queryFn: ({ signal }) => readThemePacks(signal),
  })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string>()
  const [confirmation, setConfirmation] = useState<{ file: File } | { pack: ThemePack }>()
  const activeId = state.active?.active_id ?? catalog.data?.active_id ?? BUILTIN_THEME_PACK
  const selected = catalog.data?.packs.find(pack => pack.id === activeId)

  async function perform(action: () => Promise<void>) {
    setBusy(true)
    setError(undefined)
    try { await action() }
    catch (failure) { setError(failure instanceof Error ? failure.message : String(failure)) }
    finally { setBusy(false) }
  }

  async function selectPack(id: string) {
    const active = await selectThemePack(id)
    await applyActiveThemePack(active)
    if (activeId !== id) setPreviousPack(activeId)
    await catalog.refetch({ throwOnError: true })
  }

  async function importPack(file: File, overwrite = false) {
    const response = await importThemePack(file, overwrite)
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
      await deleteThemePack(action.pack.id)
      await refreshThemePack()
      await catalog.refetch({ throwOnError: true })
    })
  }

  return <Stack role="region" aria-label="外观与材质">
    <CardHeading level={4} title={<FieldHelp id="appearance-help" title="外观与材质">
      字体、明暗和密度仅在当前浏览器生效，材质包由各设备共享。
      {selected?.description && <Disclosure summary="材质包说明"><Text>{selected.description}</Text></Disclosure>}
    </FieldHelp>} />
    <SettingRow label={<FieldHeading htmlFor={densityId} label="排版密度" />}
      reset={previousDensity && <IconButton icon="undo" label="撤销密度修改" size="sm"
        onClick={() => { applyDensity(previousDensity); setPreviousDensity(undefined) }} />}>
      <Inline gap="xs" wrap={false}>
        <Select id={densityId} value={density} onChange={event => { setPreviousDensity(density); applyDensity(event.currentTarget.value as Density) }}
          options={Object.entries(densityLabels).map(([value, label]) => ({ value, label }))} />
      </Inline>
    </SettingRow>
    <RegionFeedback operation="材质包" phase={error || catalog.error ? 'error' : catalog.isPending ? 'pending' : 'idle'}
      message={error || catalog.error?.message || (catalog.isPending ? <LoadingDots label="正在读取材质包…" inline /> : undefined)}
      action={catalog.error ? { label: '重试读取材质包', pending: catalog.isFetching, onClick: () => void catalog.refetch() } : undefined} />
    {(catalog.isPending || catalog.data) && <>
      <Field label="控制台材质包"><Select value={selected?.id ?? ''} disabled={busy || !catalog.data}
        onChange={event => { const id = event.currentTarget.value; void perform(() => selectPack(id)) }}
        options={[
          ...(!selected ? [{ value: '', label: catalog.isPending ? '—' : '当前包不可用', disabled: true }] : []),
          ...(catalog.data?.packs ?? []).map(pack => ({ value: pack.id, label: pack.name })),
        ]} /></Field>
      <Inline role="group" aria-label="管理当前材质包" justify="end" gap="sm">
        <IconButton icon="reset" label="恢复默认材质" disabled={busy || !catalog.data || activeId === BUILTIN_THEME_PACK}
          onClick={() => void perform(() => selectPack(BUILTIN_THEME_PACK))} />
        {previousPack && catalog.data?.packs.some(pack => pack.id === previousPack) && <IconButton icon="undo" label="撤销材质修改" disabled={busy}
          onClick={() => void perform(() => selectPack(previousPack))} />}
      </Inline>
    </>}
    {catalog.data && <>
      {catalog.data.packs.some(pack => pack.id !== BUILTIN_THEME_PACK) && <RecordList label="已安装材质包" layout="actions">
        {catalog.data.packs.filter(pack => pack.id !== BUILTIN_THEME_PACK).map(pack => <ListRow key={pack.id} layout="actions">
          <Text>{pack.name}</Text><Badge>{pack.version}</Badge>
          <IconButton icon="trash" variant="danger" disabled={busy} label={`删除材质包 ${pack.name}`} onClick={() => setConfirmation({ pack })} />
        </ListRow>)}
      </RecordList>}
      {catalog.data.invalid_packs.map(pack => <NoticeSurface key={pack.directory} tone="danger">
        <Text>{pack.directory} 无法使用</Text>
        {pack.errors.map((reason, index) => <Text key={index}>{reason}</Text>)}
      </NoticeSurface>)}
    </>}
    <EditForm onSubmit={upload} actions={<>
      <IconButton icon="package" label="安装材质包" type="submit" disabled={busy} />
      <DownloadButton href={`${THEME_PACK_API}/template.zip`} label="下载默认模板" />
    </>}>
      <Field label="材质包 ZIP 文件"><FilePicker name="file" accept=".zip,application/zip" required disabled={busy} /></Field>
    </EditForm>
    <DesignGallery initialTheme={currentTheme()} inheritTheme pluginPreview={<PluginExamples />} />
    <ConfirmDialog open={Boolean(confirmation)} danger title={confirmation && 'file' in confirmation ? '覆盖已安装的材质包' : '删除材质包'}
      message={confirmation && ('file' in confirmation ? `安装「${confirmation.file.name}」并覆盖已安装的同名材质包？`
        : `删除「${confirmation.pack.name}」？如果它正在使用，控制台会切回默认材质。`)}
      confirmLabel={confirmation && 'file' in confirmation ? '确认覆盖' : '确认删除'}
      onCancel={() => setConfirmation(undefined)} onConfirm={confirmAction} />
  </Stack>
}
