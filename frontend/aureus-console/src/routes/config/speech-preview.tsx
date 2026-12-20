import { FieldHelp } from './field-help'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Select } from '../../ui'
import { catalogOptions } from '../inbox/inbox-data'
import type { ConfigField } from './config-data'
import type { Group } from './structured-values'

export function speechScope(scope: string, active: string, bindings: Record<string, string>, groups: Group[]) {
  const name = bindings[scope] ?? active
  const selected = groups.find(group => group.name === name)
  if (name && !selected) return '绑定的组已改名或删除，请先调整绑定。'
  return `${bindings[scope] ? '指定会话' : '全局'} · ${name || '无发言要求'} · ${selected?.casual === false ? '保留原格式和尾句' : '可按闲聊设置整理文字'}`
}

const weights = ['weight_direct', 'weight_quote', 'weight_recall', 'weight_none']
const presets = [
  ['自动选择', [0.35, 0.25, 0.2, 0.2]],
  ['直接补发', [1, 0, 0, 0]],
  ['引用纠错', [0, 1, 0, 0]],
  ['撤回重发', [0, 0, 1, 0]],
  ['保留错字', [0, 0, 0, 1]],
] as const

export function TypoCorrection({ fields, draft, change }: {
  fields: ConfigField[]; draft: Record<string, unknown>; change: (entries: [ConfigField, string][]) => void
}) {
  const found = weights.map(name => fields.find(field => field.key === 'chinese_typo.' + name))
  const controls = found.filter((field): field is ConfigField => !!field)
  if (controls.length !== weights.length) return null
  const current = controls.map(field => draft[field.key] ?? field.original)
  const active = presets.findIndex(([, values]) => values.every((value, i) => value === current[i]))
  return <div className="qq-setting-row cfg-field">
    <div className="qq-setting-name"><FieldHelp title="纠错方式" id="typo-help">
      选择后会更新高级选项中的四项权重。仅在通道支持时引用或撤回。私聊默认不撤回，能用的方式权重全为零时会保留错字。
    </FieldHelp></div>
    <div className="qq-setting-control"><Select aria-label="纠错方式" aria-describedby="typo-help" value={active} onChange={event => {
      const preset = presets[Number(event.target.value)]
      if (preset) change(controls.map((field, index) => [field, String(preset[1][index])]))
    }}>
      {active === -1 && <option value="-1" disabled>自定义权重</option>}
      {presets.map(([label], index) => <option key={label} value={index}>{label}</option>)}
    </Select></div>
  </div>
}

export function SpeechPreview({ fields, draft }: { fields: ConfigField[]; draft: Record<string, unknown> }) {
  const [scope, select] = useState('qzone')
  const catalog = useQuery(catalogOptions)
  const choices = new Map([['qzone', 'QQ 空间']])
  for (const { key, name } of catalog.data?.conversations ?? []) {
    const value = JSON.stringify([key.platform, key.account_id, key.kind, key.recipient_id, key.temporary_group_id ?? ''])
    choices.set(value, name + ' · ' + key.recipient_id)
  }
  const value = (name: string) => draft[name] ?? fields.find(field => field.key === name)?.original
  const bindings = (value('speech_rules.bindings') ?? {}) as Record<string, string>
  const groups = (value('speech_rules.groups') ?? []) as Group[]
  const active = String(value('speech_rules.active') ?? '')
  const targets = new Map<string, string[]>()
  for (const [key, group] of Object.entries({ ...bindings, '': active })) {
    if (!group) continue
    const label = key === '' ? '全局' : choices.get(key) ?? '当前目录未找到 · ' + key
    targets.set(group, [...(targets.get(group) ?? []), label])
  }
  return <details className="cfg-preview">
    <summary>预览发言规则</summary>
    <label>按当前填写内容预览<Select value={scope} onChange={e => select(e.target.value)}>
      <option value="">未绑定的会话</option>
      {[...choices].map(([key, name]) => <option key={key} value={key}>{name}</option>)}
    </Select></label>
    <p role="status">{speechScope(scope, active, bindings, groups)}。保存并重启后生效。</p>
    {catalog.isError && <p role="alert">会话目录暂不可用，保留原绑定。</p>}
    {[...targets].map(([group, uses]) => <p key={group}>改名或删除「{group}」前请先调整使用它的设置 · {uses.join('、')}</p>)}
  </details>
}
