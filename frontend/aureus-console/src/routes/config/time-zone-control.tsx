import { useQuery } from '@tanstack/react-query'

import { typedGet } from '../../lib/typed-api'
import { LoadingDots, Inline, RegionFeedback, Select, Stack } from '../../ui'

export const timeZoneKey = ['config', 'timezones'] as const

export function zoneOptions(zones: string[]) {
  return zones.filter(zone => /^UTC[+-]\d{1,2}:\d{2}$/.test(zone))
}

export function TimeZoneControl({ value, onChange, id, label, describedBy, invalid, disabled }: {
  value: string; onChange: (value: string) => void
  id?: string; label: string; describedBy: string; invalid: boolean; disabled: boolean
}) {
  const query = useQuery({
    queryKey: timeZoneKey,
    queryFn: ({ signal }) => typedGet('/api/config/timezones', { signal }),
    staleTime: Infinity,
  })
  const options = zoneOptions(query.data ?? [])
  const unavailable = query.isError || !options.length
  return <Stack gap="xs">
    <Inline gap="xs" wrap={false}>
      <Select id={id} aria-label={label} aria-describedby={describedBy} aria-invalid={invalid || undefined}
        value={value} disabled={disabled || unavailable}
        onChange={event => {
          const zone = event.currentTarget.value
          if (options.includes(zone)) onChange(zone)
        }} options={[
          ...(!options.includes(value) ? [{ value, label: value || '跟随运行电脑', disabled: true, hidden: true }] : []),
          ...options.map(zone => ({ value: zone, label: zone })),
        ]} />
      {query.isPending && <LoadingDots label="正在读取时区…" inline />}
    </Inline>
    {!query.isPending && unavailable && <RegionFeedback operation="读取时区"
      phase="error" message="时区不可用，已保留原值"
      action={{ label: '重新读取时区', pending: query.isFetching, onClick: () => void query.refetch() }} />}
  </Stack>
}
