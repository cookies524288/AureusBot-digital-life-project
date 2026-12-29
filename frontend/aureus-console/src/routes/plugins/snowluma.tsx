import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'

import { getAuth } from '../../lib/auth'
import { platformStatusRefresh, platformStatusSignal, queryKeys } from '../../lib/query'
import { typedGet, typedPut } from '../../lib/typed-api'
import { Badge, Dialog, IconButton, Inline, LoadingDots, NavItem, RegionFeedback, Stack, Switch, Text } from '../../ui'
import { OptionRow } from '../../ui/Editing'
import { Icon } from '../../ui/icons/Icon'
import { PreviewCard, PreviewList } from '../../ui/PreviewCard'
import { accessDenied } from '../config/config-data'

const path = '/api/snowluma'
const queryKey = [...queryKeys.plugins, 'snowluma'] as const

export function SnowLumaCard() {
  const [open, setOpen] = useState(false)
  return <>
    <PreviewList label="本机插件">
      <PreviewCard title="SnowLuma" label="SnowLuma 设置" icon="settings" badges={<Badge>QQ 接入</Badge>}
        aria-haspopup="dialog" onOpen={() => setOpen(true)} />
    </PreviewList>
    {open && <SnowLumaSettings hostname={location.hostname} onClose={() => setOpen(false)} />}
  </>
}

function consoleLink(url: string | null) {
  const port = url?.match(/^http:\/\/127\.0\.0\.1:([1-9]\d{0,4})\/$/)
  return port && Number(port[1]) <= 65535 ? url : null
}

export function SnowLumaSettings({ hostname, onClose }: { hostname: string; onClose: () => void }) {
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
    ...platformStatusRefresh, queryKey, enabled: !write.isPending && !denied,
    queryFn: ({ signal }) => typedGet(path, { signal: platformStatusSignal(signal) }),
  })
  const status = denied || accessDenied(query.error) ? undefined : query.data
  const url = local && status?.running && !query.isError && !write.isPending && consoleLink(status.console_url)
  return <Dialog open title="SnowLuma 设置" onOpenChange={onClose}
    headerAction={<IconButton icon="close" label="关闭设置" onClick={onClose} />}>
    <Stack gap="sm">
      <OptionRow label="启用 SnowLuma">
        <Switch checked={status?.enabled ?? false} disabled={!local || !status || query.isError || write.isPending}
          onChange={event => write.mutate(event.currentTarget.checked)} />
      </OptionRow>
      {status && <Text role="status">{local ? status.message : '请在运行 Aureus 的电脑上管理 SnowLuma。'}</Text>}
      {url && <Inline>
        <NavItem href={url} target="_blank" rel="noopener noreferrer"><Icon name="link" />打开 SnowLuma 控制台</NavItem>
      </Inline>}
      {query.isPending && !denied && <LoadingDots label="正在读取 SnowLuma 状态…" />}
      {query.error && <RegionFeedback operation="读取 SnowLuma 状态" phase={status ? 'stale' : 'error'}
        announcement="alert" message={status ? '显示上次状态。' + query.error.message : query.error.message}
        action={{ label: '重新读取', pending: query.isFetching, onClick: () => void query.refetch() }} />}
      {write.isPending && <LoadingDots label="正在更改 SnowLuma 设置…" />}
      {write.error && <RegionFeedback operation="更改 SnowLuma 设置" phase="error"
        announcement="alert" message={write.error.message} />}
    </Stack>
  </Dialog>
}
