import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { accessDenied, configOptions, configSection } from '../config/config-data'
import { apiData, ApiError, jsonPost } from '../../lib/api'
import { getAuth } from '../../lib/auth'
import { LoadingDots, Badge, IconButton, CardHeading, Facts, Inline, NavItem, Stack, Text, Timestamp } from '../../ui'
import { CollectionFeedback } from '../../ui/Collection'
import { PluginSwitchRow } from './plugin-switch-row'

interface Catalog {
  enabled: boolean
  auto_update: boolean
  source: string
  count: number
  version: string | null
  updated_at: string | null
  error: string | null
}

const path = '/api/memes/catalog'
const queryKey = ['memes', 'catalog'] as const
type Settings = Pick<Catalog, 'enabled' | 'auto_update'>

export function MemeCatalogSettings() {
  const client = useQueryClient()
  const session = getAuth()
  const write = useMutation({
    mutationFn: (settings: Settings | 'update') => settings === 'update'
      ? apiData<Catalog>(`${path}/update`, { method: 'POST' })
      : apiData<Catalog>(path, { ...jsonPost(settings), method: 'PUT' }),
    onSuccess: result => {
      if (getAuth() === session) client.setQueryData(queryKey, result)
    },
    onError: error => {
      if (getAuth() !== session) return
      // 切换子页会卸载设置，写入撤权时必须同时移除之前读取的词库。
      if (accessDenied(error)) client.removeQueries({ queryKey })
      else void client.invalidateQueries({ queryKey })
    },
  })
  const denied = accessDenied(write.error)
  const catalog = useQuery({ queryKey, enabled: !denied, queryFn: ({ signal }) => apiData<Catalog>(path, { signal }) })
  const settings = useQuery(configOptions)
  const saved = settings.data && configSection(settings.data.config, 'heartbeat').chat_meme_lookup_enabled
  const lookup = settings.isError ? undefined : settings.data?.pending_runtime?.['heartbeat.chat_meme_lookup_enabled'] ?? saved
  const data = denied || accessDenied(catalog.error) ? undefined : catalog.data
  const unavailable = catalog.error instanceof ApiError && catalog.error.status === 404
  const readError = unavailable ? '词库状态不可用' : catalog.error?.message || (denied ? write.error?.message : undefined)
    || (data?.error !== write.error?.message ? data?.error : undefined)
  const refreshing = write.isPending && write.variables === 'update'
  const locked = write.isPending || catalog.isError
  const retry = async () => {
    const result = await catalog.refetch()
    if (denied && result.isSuccess) write.reset()
  }
  return <Stack aria-busy={catalog.isFetching || write.isPending}>
    <Stack role="region" aria-label="词库管理">
      <Inline justify="end"><NavItem href="/config?focus=heartbeat.chat_meme_lookup_enabled">查询通用梗</NavItem></Inline>
      <CollectionFeedback read={{
        operation: '词库状态', phase: readError ? 'error' : catalog.isPending ? 'pending' : 'idle',
        message: readError || (catalog.isPending ? <LoadingDots label="正在读取词库状态…" inline /> : undefined),
        announcement: readError ? 'alert' : 'status',
        detail: unavailable ? catalog.error?.message : undefined,
        action: catalog.error || denied ? { label: '重试词库', onClick: retry, pending: catalog.isFetching } : undefined,
      }} change={{
        operation: '词库操作', phase: denied ? 'idle' : write.error ? 'error' : write.isPending ? 'pending' : write.isSuccess ? 'success' : 'idle',
        announcement: write.error ? 'alert' : 'status',
        message: denied ? undefined : write.error?.message ?? (write.isSuccess
          ? write.variables === 'update' ? '词库已更新' : '设置已保存' : undefined),
      }} />
      {data && <>
        <Inline gap="sm">
          <Badge>{lookup === true ? '运行中已开' : lookup === false ? '运行中已关' : '运行状态未知'}</Badge>
          <Text>通用梗查询全程离线，优先查本机。</Text>
        </Inline>
        <Facts items={[
          { label: '词库来源', value: data.source },
          { label: '上游副本', value: data.count.toLocaleString() + ' 条' },
          { label: '版本', value: data.version || '尚未下载' },
          { label: '最近更新', value: data.updated_at && <Timestamp value={data.updated_at} label={new Date(data.updated_at).toLocaleString()} /> },
        ]} />
        <PluginSwitchRow id="meme-catalog-enabled" label="启用上游词库查询"
          description="关闭后停止自动更新，保留已下载词条。" checked={data.enabled} disabled={locked}
          defaultChecked={false} resetMessage="将关闭上游词库查询和自动更新，保留已下载词条。"
          onChange={enabled => write.mutate({ enabled, auto_update: data.auto_update && enabled })} />
        <PluginSwitchRow id="meme-catalog-auto" label="自动联网更新词库"
          description="关闭界面后仍会自动联网。手动下载或更新也会联网。" checked={data.auto_update} disabled={!data.enabled || locked}
          defaultChecked={false} resetMessage="将关闭自动联网更新，仍可手动更新词库。"
          onChange={auto_update => write.mutate({ enabled: data.enabled, auto_update })} />
        <Inline justify="end"><IconButton icon={data.count ? 'update' : 'download'} label={data.count ? '立即更新' : '下载词库'}
          disabled={!data.enabled || locked} loading={refreshing} onClick={() => write.mutate('update')} /></Inline>
      </>}
    </Stack>
    {data && <Stack role="region" aria-label="QQ 维护员指令">
        <CardHeading level={4} title="QQ 维护员指令" />
        <Inline gap="sm">
          <Text>/梗 词语</Text>
          {(!data.enabled || lookup !== true) && <Badge>
            {!data.enabled || lookup === false ? '需开启通用查询和上游词库' : '尚未确认'}
          </Badge>}
        </Inline>
        <Text>仅限获准的私聊或当前正在看的群聊。</Text>
    </Stack>}
  </Stack>
}
