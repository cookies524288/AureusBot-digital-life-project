import { useState, type ReactNode } from 'react'
import { BodyTopic } from './body-settings'
import { Button, Disclosure, Facts, FieldHelp, IconButton, Inline, Input, NavItem, Select, Stack,
  Switch, Text, Textarea } from '../../ui'
import { ParameterName, SettingRow } from '../../ui/Editing'
import type { ModelsView } from '../models/models-data'
import { configDependencyReason, configDisplayValue, configFieldEffect, configSection, dependencyKeys,
  memoLimitKey, type ConfigData, type ConfigField } from './config-data'
import { MemoCleanup, type useMemoCapacityStatus } from './memo-capacity'
import { GroupSelect, StructuredEditor } from './structured-editor'
import { structuredLabels, type Group } from './structured-values'
import { modes, numericHint } from './value-modes'
import { TimeZoneControl } from './time-zone-control'
import { planningControl, replyExample } from './reply-behavior'
import { memoryControl, memoryDescription } from './memory-settings'
import { activityDescription } from './activity-settings'
import { settingDetails, settingHints } from './setting-hints'

export const fieldId = (key: string) => `config-setting-${key}`

export function FieldControl({ field, raw, onChange, error, dependencyReason, groups = [] }: {
  field: ConfigField; raw: string | boolean | undefined; onChange: (raw: string | boolean) => void
  isQQ: boolean; error?: string; dependencyReason?: string; groups?: Group[]
}) {
  const id = fieldId(field.key)
  const controlId = field.readonly ? undefined : id
  const disabled = field.readonly || Boolean(dependencyReason)
  const describedBy = [`${id}-hint`, error && `${id}-error`, dependencyReason && `${id}-dependency`].filter(Boolean).join(' ')
  if (field.schema.type === 'boolean') {
    return <Switch id={controlId} aria-label={field.title} aria-describedby={describedBy}
      aria-invalid={error ? true : undefined} disabled={disabled} checked={typeof raw === 'boolean' ? raw : field.original === true}
      onChange={event => onChange(event.target.checked)} />
  }
  const value = String(raw ?? field.original ?? '')
  if (field.key === 'time.timezone') return <TimeZoneControl id={controlId} label={field.title}
    describedBy={describedBy} invalid={!!error} disabled={disabled} value={value} onChange={onChange} />
  if (field.key === 'speech_rules.active') return <GroupSelect id={controlId} groups={groups} value={value}
    onChange={onChange} disabled={disabled} />
  const choices = field.schema.enum ?? (field.schema.const !== undefined ? [field.schema.const] : undefined)
  if (choices) return <Select id={controlId} aria-label={field.title} aria-describedby={describedBy}
      aria-invalid={error ? true : undefined} disabled={disabled} value={value} onChange={event => onChange(event.target.value)}
    options={choices.map(value => ({ value: String(value), label: field.choiceLabels?.[value] ?? String(value) }))} />
  if (structuredLabels[field.key]) return <StructuredEditor name={field.key} raw={String(raw ?? JSON.stringify(field.original))}
    onChange={onChange} groups={groups} id={controlId} disabled={disabled} />
  if (['array', 'object'].includes(field.schema.type ?? '') && field.key !== 'heartbeat.qq_reaction_allowed_ids') {
    return <Textarea id={controlId} aria-label={field.title} aria-describedby={describedBy}
      aria-invalid={error ? true : undefined} disabled={disabled} rows={4} value={String(raw ?? JSON.stringify(field.original ?? [], null, 2))}
      onChange={event => onChange(event.target.value)} />
  }
  const numeric = field.schema.type === 'integer' || field.schema.type === 'number'
  const options = modes[field.key]
  const input = <Input id={controlId} aria-label={field.title} aria-describedby={describedBy}
      aria-invalid={error ? true : undefined} disabled={disabled} type={numeric ? 'number' : 'text'} step={field.schema.type === 'integer' ? 1 : 'any'}
    min={field.schema.minimum ?? field.schema.exclusiveMinimum} max={field.schema.maximum ?? field.schema.exclusiveMaximum}
    placeholder={field.key === 'chinese_typo.correction_delay_seconds' ? '例如 1.5-3' : undefined}
    value={raw === undefined && Array.isArray(field.original) ? field.original.join(', ') : value}
    onChange={event => onChange(event.target.value)} />
  if (!numeric || !options) return input
  return <Stack gap="xs">
    {input}
    <Inline gap="xs">{Object.entries(options.labels).map(([stored, label]) =>
      <Button type="button" size="sm" key={stored} disabled={disabled} aria-pressed={stored === value}
        onClick={() => onChange(stored)}>{label}</Button>)}</Inline>
  </Stack>
}

export function modelRequirement(key: string, models?: ModelsView) {
  const names: Record<string, string[]> = {
    'exploration.enabled': ['summarizer'],
    'indexing.auto_build_enabled': ['text_embedding', 'image_embedding'],
  }
  const required = names[key]
  if (!required) return
  if (!models?.applied_organs) return '运行模型状态未知，暂时无法确认是否可用。'
  if (!required.some(name => models.applied_organs?.includes(name))) return '当前没有已接管的适用模型，暂不可用。'
  return '已有适用模型接管。'
}

function SettingDetails({ disabled, live, children }: { disabled: boolean; live: ReactNode; children: ReactNode }) {
  const [open, setOpen] = useState(false)
  return <Disclosure summary={disabled ? '启用条件与参数详情' : '参数详情'}
    onToggle={event => { if (event.target === event.currentTarget) setOpen(event.currentTarget.open) }}>
    <Stack gap="sm">
      {children}
      {open && live}
    </Stack>
  </Disclosure>
}

interface RenderContext {
  data?: ConfigData
  fields: ConfigField[]
  draft: { pending?: string[]; raw: Record<string, string | boolean>; errors: Record<string, string>; values: Record<string, unknown> }
  updateField: (field: ConfigField, raw: string | boolean) => void
  updateFields: (entries: [ConfigField, string | boolean][]) => void
  discardField: (field: ConfigField) => void
  setRestoreTarget: (field: ConfigField) => void
  previewCleanup: (field: ConfigField) => void
  memoStatus: ReturnType<typeof useMemoCapacityStatus>
  locate: (field: ConfigField) => void
  models?: ModelsView
}

export function renderControls({ data, fields, draft, updateField, updateFields, discardField, setRestoreTarget,
  previewCleanup, memoStatus, locate, models }: RenderContext) {
  return function renderField(field: ConfigField) {
    const id = fieldId(field.key)
    const isQQ = field.tab === 'qq'
    const effect = configFieldEffect(field)
    const error = draft.errors[field.key]
    const dependencyReason = configDependencyReason(field, data, draft.raw)
    const parents = dependencyKeys(field).map(key => fields.find(item => item.key === key)).filter(item => !!item)
    const pending = data?.pending_runtime
    const parentPending = pending && parents.some(parent => Object.hasOwn(pending, parent.key))
    const active = pending && Object.hasOwn(pending, field.key)
    const model = modelRequirement(field.key, models)
    const groups = (draft.values['speech_rules.groups'] ?? (data && configSection(data.config, 'speech_rules').groups) ?? []) as Group[]
    const hint = settingHints[field.key] ?? field.hint
    const example = replyExample(field.key, fields, draft.values, models)
    const activity = data && activityDescription(field.key, data, draft.values, models)
    const memory = memoryDescription(field.key, fields, draft.values, pending, models)
    const range = field.schema.type === 'integer' || field.schema.type === 'number'
      ? numericHint(field, String(draft.raw[field.key] ?? field.original ?? '')) : ''
    const live = ['body.energy_enabled', 'feedback.enabled', 'judge.enabled'].includes(field.key) &&
      <BodyTopic keys={[field.key]} fields={fields} pending={pending ?? {}} roleplay={data?.roleplay_mode} locate={locate} />
    const warning = data?.retention_warnings?.[field.key]
    let visionDetailStatus
    if (field.key === 'vision.high_detail_images_per_request' && data) {
      const current = configSection(data.config, 'vision')
      const number = (key: string) => {
        const saved = current[key.split('.')[1]]
        const value = draft.errors[key] ? saved : draft.values[key] ?? saved
        const parsed = typeof value === 'number' ? value : NaN
        return Number.isSafeInteger(parsed) && parsed >= 0 ? parsed : Number(current[key.split('.')[1]] ?? 0)
      }
      const enabledValue = Object.hasOwn(draft.raw, 'vision.enabled')
        ? draft.raw['vision.enabled'] : current.enabled
      const total = number('vision.max_images_per_request')
      const detail = number(field.key)
      const effective = Math.min(total, detail)
      visionDetailStatus = enabledValue !== true
        ? `高画质设置保留为 ${detail} 张，开启直传后每次最多 ${effective} 张。`
        : total === 0
          ? `当前附图上限为 0，高画质设置保留为 ${detail} 张。`
          : `每次最多附图 ${total} 张，其中最多 ${effective} 张使用高画质。`
    }
    const savedZone = field.key === 'time.timezone' && field.original ? `已保存时区：${field.original}` : undefined
    const rangeHint = field.key === 'vision.high_detail_images_per_request' && range ? `取值范围 ${range.trim()} 张` : range
    const notes = [field.readonlyReason, warning, rangeHint, settingDetails[field.key], savedZone,
      visionDetailStatus, example, activity, memory, parentPending && '前提更改待重启，当前仍使用原值。']
    return <SettingRow key={field.key} label={
        <FieldHelp id={`${id}-help`} title={field.title}>
          <Text id={`${id}-hint`}>{hint}</Text>
          <SettingDetails disabled={Boolean(dependencyReason)} live={live}>
            <Text>{effect}</Text>
            <ParameterName name={field.key} />
            {dependencyReason && <Text id={`${id}-dependency`}>{dependencyReason}</Text>}
            {parents.length > 0 && <Stack gap="sm">
              {parents.map(parent => <Button key={parent.key} type="button" size="sm" onClick={() => locate(parent)}>
                查看{parent.title}</Button>)}
            </Stack>}
            {notes.map((note, index) => note && <Text key={index}>{note}</Text>)}
            {field.source && <Facts items={[{ label: '开发默认值', value: String(field.defaultValue) }, { label: '来源', value: field.source }]} />}
            {field.readonly && field.key !== 'heartbeat.chat_meme_glossary' &&
              <Text>部署参数请在数据目录的 config/aureus.toml 中修改，保存后重启。</Text>}
            {model && <Text>{model} <NavItem href="/organs">查看模型分工</NavItem></Text>}
          </SettingDetails>
        </FieldHelp>
      }
      reset={field.canRestore && <IconButton size="sm" icon="reset"
          disabled={Boolean(dependencyReason || draft.pending)} label={`恢复${field.title}默认值`} onClick={() => setRestoreTarget(field)} />}
      feedback={<>
        {field.key === memoLimitKey && !field.readonly && !dependencyReason && <MemoCleanup
          capacity={memoStatus} saved={Number(field.original)} disabled={Boolean(draft.pending || Object.hasOwn(draft.raw, field.key))}
          preview={() => previewCleanup(field)} />}
        {active && <Disclosure summary="待重启，查看差异">
          <Text>当前运行值为 {configDisplayValue(field, pending[field.key])}</Text>
          <Text>已保存值为 {configDisplayValue(field, field.original)}</Text>
        </Disclosure>}
        {error && <Text id={`${id}-error`} role="alert">{error}</Text>}
        {Object.hasOwn(draft.raw, field.key) && <IconButton icon="close" label="放弃本项修改" type="button" size="sm"
          onClick={() => discardField(field)} />}
      </>}>
        {field.key === 'heartbeat.chat_meme_glossary'
          ? <Text id={id} tabIndex={-1}>自定义 {data?.chat_meme_glossary_count ?? '条数未知'} 条</Text>
          : field.source ? <Text id={id} tabIndex={-1}>{String(field.original)}</Text>
          : field.readonly ? <Stack id={id} tabIndex={-1}>
            <FieldControl field={field} raw={undefined} isQQ={isQQ} onChange={() => undefined} /></Stack>
          : memoryControl(field, id, fields, draft.values, updateFields)
            ?? planningControl(field, id, fields, draft.values, models, updateFields) ?? <FieldControl field={field} groups={groups} raw={draft.raw[field.key]} isQQ={isQQ} error={error} dependencyReason={dependencyReason}
            onChange={raw => updateField(field, raw)} />}
    </SettingRow>
  }
}
