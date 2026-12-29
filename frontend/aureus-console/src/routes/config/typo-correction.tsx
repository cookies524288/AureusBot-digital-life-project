import { Disclosure, FieldHelp, Select, Text } from '../../ui'
import { SettingRow } from '../../ui/Editing'
import type { ConfigField } from './config-data'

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
  return <SettingRow label={<FieldHelp title="纠错方式" id="typo-help">
      切换纠错方式会同步更新高级选项中的四项权重。
      <Disclosure summary="纠错规则">
        <Text>引用和撤回需要通道支持，私聊默认不撤回。</Text>
        <Text>可用方式的权重全为零时保留错字。</Text>
      </Disclosure>
    </FieldHelp>}>
    <Select aria-label="纠错方式" aria-describedby="typo-help" value={active} onChange={event => {
      const preset = presets[Number(event.target.value)]
      if (preset) change(controls.map((field, index) => [field, String(preset[1][index])]))
    }} options={[
      ...(active === -1 ? [{ value: '-1', label: '自定义权重', disabled: true }] : []),
      ...presets.map(([label], index) => ({ label, value: String(index) })),
    ]} />
  </SettingRow>
}
