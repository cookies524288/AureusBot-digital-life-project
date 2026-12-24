import { useQuery } from '@tanstack/react-query'
import type { ComponentProps } from 'react'

import { typedGet } from '../../lib/typed-api'
import { Button, Select, Stack } from '../../ui'

export const timeZoneKey = ['config', 'timezones'] as const

export function zoneOptions(zones: string[]) {
  return zones.filter(zone => /^UTC[+-]\d{1,2}:\d{2}$/.test(zone))
}

export function TimeZoneControl({ value, onChange, attributes }: {
  value: string; onChange: (value: string) => void; attributes: ComponentProps<typeof Select>
}) {
  const query = useQuery({
    queryKey: timeZoneKey,
    queryFn: ({ signal }) => typedGet('/api/config/timezones', { signal }),
    staleTime: Infinity,
  })
  const options = zoneOptions(query.data ?? [])
  const unavailable = query.isError || !options.length
  return <Stack gap="xs">
    <Select {...attributes} value={value} disabled={attributes.disabled || unavailable}
      onChange={event => {
        const zone = event.currentTarget.value
        if (options.includes(zone)) onChange(zone)
      }}>
      {!options.includes(value) && <option value={value} disabled hidden>{value || '跟随运行电脑'}</option>}
      {options.map(zone => <option key={zone} value={zone}>{zone}</option>)}
    </Select>
    {query.isPending ? <p role="status">正在读取时区…</p>
      : unavailable && <p role="alert">时区列表不可用，已保留原值。
        <Button type="button" size="sm" onClick={() => void query.refetch()}>重新读取时区</Button>
      </p>}
  </Stack>
}
