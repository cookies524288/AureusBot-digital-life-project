import { FieldHelp } from './field-help'
import { BodyTopic } from './body-settings'
import { Button, IconButton, Input, Select, Stack, Switch, Textarea } from '../../ui'
import { Icon } from '../../ui/icons/Icon'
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

export const fieldId = (key: string) => `config-setting-${key}`

export function FieldControl({ field, raw, onChange, error, dependencyReason, groups = [] }: {
  field: ConfigField; raw: string | boolean | undefined; onChange: (raw: string | boolean) => void
  isQQ: boolean; error?: string; dependencyReason?: string; groups?: Group[]
}) {
  const id = fieldId(field.key)
  const attributes = { id: field.readonly ? undefined : id, 'aria-label': field.title,
    'aria-describedby': [`${id}-hint`, error && `${id}-error`, dependencyReason && `${id}-dependency`].filter(Boolean).join(' '),
    'aria-invalid': error ? true : undefined, disabled: field.readonly || Boolean(dependencyReason) }
  if (field.schema.type === 'boolean') {
    return <Switch {...attributes} checked={typeof raw === 'boolean' ? raw : field.original === true}
      onChange={event => onChange(event.target.checked)} />
  }
  const value = String(raw ?? field.original ?? '')
  if (field.key === 'time.timezone') return <TimeZoneControl value={value} onChange={onChange} attributes={attributes} />
  if (field.key === 'speech_rules.active') return <GroupSelect id={attributes.id} groups={groups} value={value}
    onChange={onChange} disabled={attributes.disabled} />
  const choices = field.schema.enum ?? (field.schema.const !== undefined ? [field.schema.const] : undefined)
  if (choices) return <Select {...attributes} value={value} onChange={event => onChange(event.target.value)}>
    {choices.map(choice => <option key={choice} value={choice}>{field.choiceLabels?.[choice] ?? choice}</option>)}
  </Select>
  if (structuredLabels[field.key]) return <StructuredEditor name={field.key} raw={String(raw ?? JSON.stringify(field.original))}
    onChange={onChange} groups={groups} id={attributes.id} disabled={attributes.disabled} />
  if (['array', 'object'].includes(field.schema.type ?? '') && field.key !== 'heartbeat.qq_reaction_allowed_ids') {
    return <Textarea {...attributes} rows={4} value={String(raw ?? JSON.stringify(field.original ?? [], null, 2))}
      onChange={event => onChange(event.target.value)} />
  }
  const numeric = field.schema.type === 'integer' || field.schema.type === 'number'
  const options = modes[field.key]
  const input = <Input {...attributes} type={numeric ? 'number' : 'text'} step={field.schema.type === 'integer' ? 1 : 'any'}
    min={field.schema.minimum ?? field.schema.exclusiveMinimum} max={field.schema.maximum ?? field.schema.exclusiveMaximum}
    placeholder={field.key === 'chinese_typo.correction_delay_seconds' ? '例如 1.5-3' : undefined}
    value={raw === undefined && Array.isArray(field.original) ? field.original.join(', ') : value}
    onChange={event => onChange(event.target.value)} />
  if (!numeric || !options) return input
  return <Stack gap="xs">
    {input}
    <div className="config-modes">{Object.entries(options.labels).map(([stored, label]) =>
      <Button type="button" size="sm" key={stored} disabled={attributes.disabled} aria-pressed={stored === value}
        onClick={() => onChange(stored)}>{label}</Button>)}</div>
  </Stack>
}

const settingHints: Record<string, string> = {
  'memory.recall_enabled': '切换模式会同步修改规划前自动召回，后者也影响简略画像。多人同时发言时跳过针对本人的回忆提示。工作记忆、共享范围与后台索引不变。',
  'memory.heuristic_recall_enabled': '控制自然联想和简略画像。简略画像还需开启回复参考人物资料且画像条数大于零，可独立于长期检索使用。',
  'language.curation_mode': '仅影响定期整理。扩展检查可能调用模型并产生费用，关闭后保留已选方式。',
  'language.expression_selector_enabled': '仅控制重排序成功后是否额外调用快速模型。重排序缺失或失败时，即使关闭也会尝试快速模型，可能产生费用。',
  'language.expression_rerank_min_score': '仅重排序成功且关闭二次终选时使用。全部低于阈值时不注入表达。',
  'vision.enabled': '支持看图的规划器和回复器可以接收普通图片和缺少画面说明的表情包。上限为零时不附图。后台图片说明和索引分别控制。',
  'vision.history_scan_limit': '直传选图与后台说明共用的回看条数。选图也包括缺少画面说明的表情包，不改变文字上下文。',
  'vision.similar_caption_hints': '两张截图可能只差一个数字。相似图片的说明只作未确认的提示，不能代替原图识别。关闭后仍可复用相同原图的说明，不影响表情包匹配。',
  'vision.continue_recognition_on_switch': '开启后，切换会话时已接收的识图任务可以继续，仍需通过权限检查。关闭后会取消原会话的任务。串行调用时始终优先处理前台请求。',
  'vision.text_image_wait_seconds': '纯文本规划和回复每轮共用一次等待，只等已在识别的本轮图片。支持看图的模型不等待。填零或串行调用时不等待，发送前仍会读取已有说明。',
  'persona_growth.enabled': '独立于日记开关，需要成长证据。人设页可逐层锁定自主修改，你仍可手动编辑。',

  'style_guard.rules': '按顺序匹配并替换回复内容。停用单条规则可以保留原文，替换为空会移除匹配内容。',
  'style_guard.policy_error_patterns': '使用 Python 正则表达式识别上游错误。保留原始反斜杠，无需额外转义。',
  'speech_rules.groups': '回复时只加入启用的规则。每组最多 20 条，按显示顺序使用。',
  'speech_rules.bindings': '会话绑定优先于全局组。移除绑定后使用全局组。',
  'chinese_typo.blacklist': '逐字保护。输入“北京”，其他词里的“北”和“京”也不会被替换。',
  'qzone.allowed_friend_account_ids': '限制可互动的好友，不限制发帖读者。不限账号时，所有好友都在范围内。',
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
    return <div key={field.key} className="qq-setting-row cfg-field">
      <div className="qq-setting-name">
        <FieldHelp id={`${id}-help`} title={field.title} live={live}>
          <span id={`${id}-hint`}>{hint} {field.readonlyReason} {warning !== hint && warning} {range}</span>
          {dependencyReason && <p id={`${id}-dependency`}>{dependencyReason}</p>}
          {field.key === 'heartbeat.reply_review_window_seconds' && <p>例如设置 60 秒，首次回复结果返回超过一分钟再被驳回时，就不再继续重试。</p>}
          {field.key === 'time.timezone' && Boolean(field.original) && <p>已保存时区：{String(field.original)}</p>}
          {field.key === 'qzone.allowed_friend_account_ids' && <p>空列表允许所有好友。扩大范围请明确选择“所有好友”。</p>}
          {field.key === 'heartbeat.chat_meme_glossary' && <p>在数据目录的 config/aureus.toml 中编辑。</p>}
          {field.source && <p>开发默认值 {String(field.defaultValue)} · 来源：{field.source}</p>}
          {field.readonly && <p>仅供查看。部署参数请在数据目录的 config/aureus.toml 对应分区修改，保存后重启。</p>}
          {example && <p>{example}</p>}
          {activity && <p>{activity}</p>}
          {memory && <p>{memory}</p>}
          {model && <p>{model} <a href="/organs">查看模型分工</a></p>}
          {parentPending && <p>前提有待重启的更改。当前运行仍使用原值。</p>}
          <p>{effect}</p>
          <span className="cfg-tech"><code className="mono cfg-path">{field.key}</code></span>
          {parents.map(parent => <Button key={parent.key} type="button" size="sm" onClick={() => locate(parent)}>
            查看{parent.title}</Button>)}
        </FieldHelp>
      </div>
      <div className="qq-setting-control">
        {field.key === 'heartbeat.chat_meme_glossary'
          ? <p id={id} tabIndex={-1}>自定义 {data?.chat_meme_glossary_count ?? '条数未知'} 条</p>
          : field.source ? <div id={id} tabIndex={-1}>{String(field.original)}</div>
          : field.readonly ? <div id={id} tabIndex={-1}>
            <FieldControl field={field} raw={undefined} isQQ={isQQ} onChange={() => undefined} /></div>
          : memoryControl(field, id, fields, draft.values, updateFields)
            ?? planningControl(field, id, fields, draft.values, models, updateFields) ?? <FieldControl field={field} groups={groups} raw={draft.raw[field.key]} isQQ={isQQ} error={error} dependencyReason={dependencyReason}
            onChange={raw => updateField(field, raw)} />}
        {field.canRestore && <IconButton size="sm" className="qq-setting-restore" icon="refresh"
          disabled={Boolean(dependencyReason || draft.pending)} label={`恢复${field.title}默认值`} onClick={() => setRestoreTarget(field)} />}
        {field.key === memoLimitKey && !field.readonly && !dependencyReason && <MemoCleanup
          capacity={memoStatus} saved={Number(field.original)} disabled={Boolean(draft.pending || Object.hasOwn(draft.raw, field.key))}
          preview={() => previewCleanup(field)} />}
        {active && <details className="config-pending">
          <summary>待重启，查看差异</summary>
          <p>当前运行值为 {configDisplayValue(field, pending[field.key])}</p>
          <p>已保存值为 {configDisplayValue(field, field.original)}</p>
        </details>}
        {error && <p id={`${id}-error`} role="alert">{error}</p>}
        {Object.hasOwn(draft.raw, field.key) && <Button type="button" size="sm" onClick={() => discardField(field)}><Icon name="close" />放弃本项修改</Button>}
      </div>
    </div>
  }
}
