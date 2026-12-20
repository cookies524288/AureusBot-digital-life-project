import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { configOptions, configSection } from '../config/config-data'
import { apiData, jsonPost } from '../../lib/api'
import { Button, Inline, Stack, Switch } from '../../ui'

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
  const catalog = useQuery({ queryKey, queryFn: ({ signal }) => apiData<Catalog>(path, { signal }) })
  const write = useMutation({
    mutationFn: (settings: Settings | 'update') => settings === 'update'
      ? apiData<Catalog>(`${path}/update`, { method: 'POST' })
      : apiData<Catalog>(path, { ...jsonPost(settings), method: 'PUT' }),
    onSuccess: result => client.setQueryData(queryKey, result),
    onError: () => { void client.invalidateQueries({ queryKey }) },
  })
  const settings = useQuery(configOptions)
  const saved = settings.data && configSection(settings.data.config, 'heartbeat').chat_meme_lookup_enabled
  const lookup = settings.isError ? undefined : settings.data?.pending_runtime?.['heartbeat.chat_meme_lookup_enabled'] ?? saved
  const data = catalog.data
  const error = write.error?.message || catalog.error?.message || data?.error
  return <section aria-labelledby="meme-catalog-title" aria-busy={catalog.isPending || write.isPending}>
    <h3 id="meme-catalog-title">上游梗词库</h3>
    {catalog.isPending && <p role="status">正在读取词库状态…</p>}
    {error && <p className="console-page-error" role="alert">{error}</p>}
    {data && <Stack>
      <p>聊天工具 · 「设置 → 聊天与回复 → 聊天工具 → 查询通用梗」
        {typeof lookup === 'boolean' ? (lookup ? '运行中已开' : '运行中已关') : '运行状态未知'}。
        开启后优先查本机自定义、导入和内置词条，再查已启用的上游副本。查询过程不联网。</p>
      <p>QQ 主人指令 <code>/梗 词语</code> · {!data.enabled || lookup === false ? '开关条件未满足' : lookup === true ? '开关条件已满足' : '尚未确认'}。
        需同时开启通用查询和上游词库，仅限获准的主人私聊或当前正在看的群聊，以独立文字发送。</p>
      <dl className="marketplace-card-status">
        <div><dt>词库来源</dt><dd>{data.source}</dd></div>
        <div><dt>上游副本词条</dt><dd>{data.count.toLocaleString()} 条</dd></div>
        <div><dt>版本</dt><dd>{data.version || '尚未下载'}</dd></div>
        {data.updated_at && <div><dt>最近更新</dt><dd><time dateTime={data.updated_at}>{new Date(data.updated_at).toLocaleString()}</time></dd></div>}
      </dl>
      <p>关闭上游查询会一并关闭自动更新，保留已下载词条。聊天工具仍可按通用查询开关查本机词条。</p>
      <Inline><Switch id="meme-catalog-enabled" checked={data.enabled} disabled={write.isPending}
        onChange={event => write.mutate({ enabled: event.currentTarget.checked, auto_update: data.auto_update && event.currentTarget.checked })} />
        <label htmlFor="meme-catalog-enabled">启用上游词库查询</label></Inline>
      <Inline><Switch id="meme-catalog-auto" checked={data.auto_update} disabled={!data.enabled || write.isPending}
        onChange={event => write.mutate({ enabled: data.enabled, auto_update: event.currentTarget.checked })} />
        <label htmlFor="meme-catalog-auto">自动联网更新词库</label></Inline>
      <p>自动更新由插件后台定时检查，到期后联网下载，与打开或关闭扩展界面无关。手动下载或更新也会联网。</p>
      <Inline><Button disabled={!data.enabled || write.isPending} onClick={() => write.mutate('update')}>
        {write.isPending && write.variables === 'update' ? '正在更新…' : data.count ? '立即更新' : '下载词库'}
      </Button></Inline>
    </Stack>}
  </section>
}
