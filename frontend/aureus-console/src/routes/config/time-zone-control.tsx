import { useQuery } from '@tanstack/react-query'
import type { ComponentProps } from 'react'

import { typedGet } from '../../lib/typed-api'
import { Button, Select, Stack } from '../../ui'

const preferred: Record<string, string> = {
  'Asia/Shanghai': '中国 · 上海', 'Asia/Hong_Kong': '中国 · 香港', 'Asia/Macau': '中国 · 澳门',
  'Asia/Taipei': '中国 · 台北', 'Asia/Urumqi': '中国 · 乌鲁木齐', 'Asia/Tokyo': '日本 · 东京',
  'Asia/Seoul': '韩国 · 首尔', 'Asia/Singapore': '新加坡', 'Asia/Bangkok': '泰国 · 曼谷',
  'Asia/Kolkata': '印度 · 加尔各答', 'Europe/London': '英国 · 伦敦', 'Europe/Berlin': '德国 · 柏林',
  'Europe/Paris': '法国 · 巴黎', 'Europe/Moscow': '俄罗斯 · 莫斯科', 'Australia/Sydney': '澳大利亚 · 悉尼',
  'Pacific/Auckland': '新西兰 · 奥克兰', 'America/New_York': '美国 · 纽约', 'America/Chicago': '美国 · 芝加哥',
  'America/Los_Angeles': '美国 · 洛杉矶', 'America/Toronto': '加拿大 · 多伦多',
  'America/Vancouver': '加拿大 · 温哥华', UTC: '协调世界时（UTC）',
}

export function zoneOptions(names: string[], current: string) {
  const available = new Set(names)
  const options = Object.keys(preferred).filter(zone => available.has(zone))
  if (current && !available.has(current)) options.unshift(current)
  return [...options, ...names.filter(name => !preferred[name])].map(name => ({
    name, label: preferred[name] ?? (name === current && !available.has(name) ? `现有时区 · ${name}` : name),
  }))
}

export function TimeZoneControl({ value, onChange, attributes }: {
  value: string; onChange: (value: string) => void; attributes: ComponentProps<typeof Select>
}) {
  const query = useQuery({
    queryKey: ['config', 'timezones'],
    queryFn: ({ signal }) => typedGet('/api/config/timezones', { signal }),
    staleTime: Infinity,
  })
  const unavailable = query.isError || !query.data?.length
  return <Stack gap="xs">
    <Select {...attributes} value={value} disabled={attributes.disabled || unavailable}
      onChange={event => {
        const zone = event.currentTarget.value
        if (!zone || query.data?.includes(zone)) onChange(zone)
      }}>
      <option value="">跟随运行 Aureus 的电脑</option>
      {zoneOptions(query.data ?? [], value).map(({ name, label }) => <option key={name} value={name}>{label}</option>)}
    </Select>
    {value && <small>{value}</small>}
    {query.isPending ? <p role="status">正在读取运行电脑的时区…</p>
      : unavailable && <p role="alert">时区列表不可用，已保留原值。
        <Button type="button" size="sm" onClick={() => void query.refetch()}>重新读取时区</Button>
      </p>}
  </Stack>
}
