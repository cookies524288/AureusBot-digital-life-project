import type { EndpointResponse } from '../lib/typed-api'

type Readings = Pick<EndpointResponse<'GET /api/overview'>, 'state_text' | 'energy_level' | 'energy_tier'>

// Keep the original line positions for the overview's three-line preview.
export function statusLines({ state_text, energy_level, energy_tier }: Readings) {
  const energy = energy_level === null ? '精力 不限（没设月度上限）'
    : `精力 ${Math.round(energy_level * 100)}%（${energy_tier}档）`
  return state_text.split('\n').map(line => line.trim()).filter(Boolean).map(line => {
    if (line === '我现在待机中。' || line === '我现在在待机。' || line === energy) return ''
    const reading = line.startsWith(energy + '，信心 ') ? line.slice(energy.length + 1) : line
    return /^信心 (?:[^，。]+：)?没有数据$/.test(reading) ? '' : reading
  })
}
