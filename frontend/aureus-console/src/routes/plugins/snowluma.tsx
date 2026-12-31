import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { getAuth } from '../../lib/auth'
import { platformStatusRefresh, platformStatusSignal, queryKeys } from '../../lib/query'
import { typedGet, typedPut } from '../../lib/typed-api'
import { Inline, LoadingDots, NavItem, RegionFeedback, Stack, Switch } from '../../ui'
import { PluginSwitchRow } from './plugin-switch-row'
import type { FieldControlProps } from '../../ui/Field'
import { Icon } from '../../ui/icons/Icon'
import { accessDenied } from '../config/config-data'

const path = '/api/snowluma'
const queryKey = [...queryKeys.plugins, 'snowluma'] as const

export const snowLumaSummary = '通过本机 SnowLuma 连接 QQ，在独立控制台扫码登录。'

function consoleLink(url: string | null) {
  const port = url?.match(/^http:\/\/127\.0\.0\.1:([1-9]\d{0,4})\/$/)
  return port && Number(port[1]) <= 65535 ? url : null
}

export function useSnowLuma(enabled: boolean, hostname = globalThis.location?.hostname) {
  const local = ['localhost', '127.0.0.1', '[::1]'].includes(hostname)
  const session = getAuth()
  const client = useQueryClient()
  const write = useMutation({
    mutationFn: (enabled: boolean) => typedPut(path, { enabled }),
    onMutate: () => client.cancelQueries({ queryKey }),
    onSuccess: result => {
      if (getAuth() === session) client.setQueryData(queryKey, result)
    },
    onError: error => {
      if (getAuth() !== session) return
      if (accessDenied(error)) client.removeQueries({ queryKey })
      else void client.invalidateQueries({ queryKey })
    },
  })
  const denied = accessDenied(write.error)
  const query = useQuery({
    ...platformStatusRefresh, queryKey, enabled: enabled && !write.isPending && !denied,
    queryFn: ({ signal }) => typedGet(path, { signal: platformStatusSignal(signal) }),
  })
  const status = !enabled || denied || accessDenied(query.error) ? undefined : query.data
  const url = local && status?.running && !query.isError && !write.isPending && consoleLink(status.console_url)
  async function refresh() {
    if (!enabled || write.isPending) return
    const result = await query.refetch()
    if (result.isSuccess && write.isError && getAuth() === session) write.reset()
  }
  return {
    status, url, local, refresh, change: write.mutate, busy: write.isPending,
    disabled: !local || !status || query.isError || write.isPending,
    loading: enabled && query.isPending && !denied, refreshing: query.isFetching,
    readError: query.error, writeError: write.error,
  }
}

export type SnowLumaControl = ReturnType<typeof useSnowLuma>

export function SnowLumaSwitch({ control, id, 'aria-describedby': description }: { control: SnowLumaControl } & FieldControlProps) {
  return <Switch id={id} aria-describedby={description} aria-label="启用 SnowLuma"
    checked={control.status?.enabled ?? false} disabled={control.disabled}
    onChange={event => control.change(event.currentTarget.checked)} />
}

export function SnowLumaFeedback({ control }: { control: SnowLumaControl }) {
  const { status, loading, busy, readError, writeError, refresh, refreshing } = control
  const retry = { label: '重新读取', pending: refreshing, onClick: refresh }
  return <>
    {loading && <LoadingDots label="正在读取 SnowLuma 状态…" />}
    {readError && <RegionFeedback operation="读取 SnowLuma 状态" phase={status ? 'stale' : 'error'}
      announcement="alert" message={status ? '显示上次状态。' + readError.message : readError.message}
      action={retry} />}
    {busy && <LoadingDots label="正在更改 SnowLuma 设置…" />}
    {writeError && !readError && <RegionFeedback operation="更改 SnowLuma 设置" phase="error"
      announcement="alert" message={writeError.message} action={retry} />}
  </>
}

export function SnowLumaSettings({ control }: { control: SnowLumaControl }) {
  const { status, url, local } = control
  return <Stack>
    <Stack role="region" aria-label="SnowLuma 设置">
      <PluginSwitchRow id="snowluma-enabled" label="启用 SnowLuma"
        description={local ? status?.message : '请在运行 Aureus 的电脑上管理 SnowLuma。'}
        checked={status?.enabled ?? false} disabled={control.disabled} onChange={control.change}
        defaultChecked={false} resetMessage="将关闭 SnowLuma 并停止 QQ 接入，保留账号和连接配置。" />
      {url && <Inline>
        <NavItem href={url} target="_blank" rel="noopener noreferrer"><Icon name="link" />打开 SnowLuma 控制台</NavItem>
      </Inline>}
      <SnowLumaFeedback control={control} />
    </Stack>
  </Stack>
}
