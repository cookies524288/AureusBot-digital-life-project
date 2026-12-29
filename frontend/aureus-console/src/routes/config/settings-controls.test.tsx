import { FieldHelp } from '../../ui'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test, vi } from 'vitest'
import { configDependencyReason, parseConfigValue, type ConfigData, type ConfigField } from './config-data'
import { FieldControl, modelRequirement, renderControls } from './settings-controls'
import { searchDestinations } from './destinations'
import { settingHints } from './setting-hints'
import { useMemoCapacityStatus } from './memo-capacity'
import { encodeRows, type SettingsRow } from './structured-values'
import { automaticKeys, editDraft, emptyDraft, removeFields, type Entry } from './runtime-draft'
import { modes, numericHint } from './value-modes'
import type { ModelsView } from '../models/models-data'

function setting(key: string, original: unknown = 45) {
  const [section, field] = key.split('.')
  return { key, section, field, title: '测试项', schema: { type: 'number', minimum: 0, maximum: 3600 },
    original, defaultValue: 45, canRestore: true } as ConfigField
}

test('Field summaries are a short sentence and preserve the cost and deletion warnings', () => {
  for (const [key, hint] of Object.entries(settingHints)) {
    expect(hint, key).toMatch(/^[^。！？；\n]{1,31}。$/)
    expect(hint, key).not.toMatch(/不代表|不说明|不等于|不意味着/)
  }
  for (const key of ['exploration.enabled', 'memory.image_paid_compensation_enabled', 'heartbeat.planner_subagent_enabled'])
    expect(settingHints[key]).toContain('费用')
  for (const key of ['body.sample_retention_days', 'snapshots.max_total_megabytes', 'heartbeat.memos_max_items'])
    expect(settingHints[key]).toContain('永久删除')
})

test('Settings search keeps both schema keywords and the visible summary', () => {
  const field = { ...setting('qzone.bot_work_directory'), tab: 'qzone', hint: 'Gallery 子目录' }
  expect(searchDestinations([field], 'Gallery 绝对路径', true).map(item => item.key)).toEqual([field.key])
})

test('The setting name opens its tooltip independently of a disabled control', () => {
  const onChange = vi.fn()
  const field = { ...setting('vision.enabled', true), schema: { type: 'boolean' } }
  const markup = renderToStaticMarkup(<form><FieldControl field={field} raw={undefined} isQQ={false} dependencyReason="已关闭" onChange={onChange} />
    <FieldHelp id="test-help" title="测试项">帮助信息</FieldHelp></form>)
  expect(markup).toMatch(/disabled=""[^>]*checked=""/)
  expect(markup).toMatch(/<button[^>]*aria-describedby="test-help"[^>]*type="button"[^>]*>测试项<\/button>/)
  expect(markup).toMatch(/role="tooltip" popover="auto">.*帮助信息/)
  expect(markup).not.toContain('收起帮助')
  expect(onChange).not.toHaveBeenCalled()
})

test('Image preparation stays editable when direct vision is disabled', () => {
  const field = setting('vision.max_images_per_request')
  const data = { config: { vision: { enabled: false, max_images_per_request: 0 } }, schema: {}, exists: true, readonly: [],
    no_default: [], password_sections: [], biochemical_sources: {}, chat_meme_glossary_count: 0 } as ConfigData
  expect(configDependencyReason(field, data, {})).toContain('先开启')
  expect(configDependencyReason(field, data, { 'vision.enabled': true })).toBeUndefined()
  const threshold = { ...setting('vision.image_compression_threshold_mb', 1.5), schema: { type: 'number', minimum: 0, maximum: 8 } }
  for (const control of [threshold, setting('vision.image_max_side')]) {
    expect(configDependencyReason(control, data, {})).toBeUndefined()
    expect(configDependencyReason(control, data, { 'vision.enabled': true, 'vision.max_images_per_request': '0' })).toBeUndefined()
  }
  const markup = renderToStaticMarkup(<FieldControl field={threshold} raw="0.75" isQQ={false} onChange={vi.fn()} />)
  expect(markup).toContain('step="any"')
  expect(markup).toContain('value="0.75"')
  for (const value of [0, 0.75, 8]) expect(parseConfigValue(threshold, String(value)).value).toBe(value)
  for (const value of [-0.1, 8.1]) expect(parseConfigValue(threshold, String(value)).error).toBeTruthy()
})

test('Vision controls explain the shared six-image and three-detail defaults', () => {
  const total = { ...setting('vision.max_images_per_request', 6), tab: 'vision', title: '单次附图上限',
    schema: { type: 'integer', minimum: 0, maximum: 10 }, defaultValue: 6 } as ConfigField
  const detail = { ...setting('vision.high_detail_images_per_request', 3), tab: 'vision', title: '其中高画质张数',
    schema: { type: 'integer', minimum: 0, maximum: 10 }, defaultValue: 3 } as ConfigField
  const data = { config: { vision: { enabled: true, max_images_per_request: 6, high_detail_images_per_request: 3 } },
    schema: {}, exists: true, readonly: [], no_default: [], password_sections: [], biochemical_sources: {},
    chat_meme_glossary_count: 0 } as ConfigData
  function Settings() {
    const controls = renderControls({ data, fields: [total, detail], draft: emptyDraft(),
      memoStatus: useMemoCapacityStatus(false), updateField: vi.fn(), updateFields: vi.fn(), discardField: vi.fn(),
      setRestoreTarget: vi.fn(), previewCleanup: vi.fn(), locate: vi.fn() })
    return <>{controls(total)}{controls(detail)}</>
  }
  const markup = renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}>
    <Settings />
  </QueryClientProvider>)
  expect(markup).toContain('默认最多 6 张')
  expect(markup).toContain('默认 3 张')
  expect(markup).toContain('取值范围 0–10 张')
  expect(markup).toContain('128 像素缩略图')
  expect(markup).toContain('保存值仍保留')
})

type VisionControlScenario = {
  enabled: boolean; total: number; detail: number; draftDetail?: number; invalidDraft?: string
  raw: Record<string, string | boolean>; disabled: boolean; message: string
}

test.each<VisionControlScenario>([
  { enabled: false, total: 2, detail: 8, raw: {}, disabled: true, message: '高画质设置保留为 8 张，开启直传后每次最多 2 张' },
  { enabled: false, total: 2, detail: 8, draftDetail: 9, raw: {}, disabled: true, message: '高画质设置保留为 9 张，开启直传后每次最多 2 张' },
  { enabled: true, total: 6, detail: 3, invalidDraft: '', raw: {}, disabled: false, message: '其中最多 3 张使用高画质' },
  { enabled: false, total: 2, detail: 8, raw: { 'vision.enabled': true }, disabled: false, message: '每次最多附图 2 张，其中最多 2 张使用高画质' },
  { enabled: true, total: 0, detail: 8, raw: {}, disabled: true, message: '当前附图上限为 0，高画质设置保留为 8 张' },
  { enabled: true, total: 0, detail: 8, draftDetail: 8, raw: { 'vision.max_images_per_request': '1' }, disabled: false, message: '每次最多附图 1 张，其中最多 1 张使用高画质' },
  { enabled: true, total: 1, detail: 3, raw: {}, disabled: false, message: '其中最多 1 张使用高画质' },
  { enabled: true, total: 6, detail: 0, raw: {}, disabled: false, message: '其中最多 0 张使用高画质' },
  { enabled: true, total: 10, detail: 10, raw: {}, disabled: false, message: '其中最多 10 张使用高画质' },
  { enabled: true, total: 6, detail: 3, draftDetail: 8, raw: {}, disabled: false, message: '每次最多附图 6 张，其中最多 6 张使用高画质' },
])('Actual detail control retains its value and shows the effective cap for $enabled/$total/$detail', scenario => {
  const totalField = { ...setting('vision.max_images_per_request', 6), tab: 'vision', title: '单次附图上限',
    schema: { type: 'integer', minimum: 0, maximum: 10 }, defaultValue: 6 } as ConfigField
  const detailField = { ...setting('vision.high_detail_images_per_request', scenario.detail), tab: 'vision',
    title: '其中高画质张数', schema: { type: 'integer', minimum: 0, maximum: 10 }, defaultValue: 3 } as ConfigField
  const enabledField = { ...setting('vision.enabled', scenario.enabled), schema: { type: 'boolean' } } as ConfigField
  const data = { config: { vision: { enabled: scenario.enabled, max_images_per_request: scenario.total,
    high_detail_images_per_request: scenario.detail } }, schema: {}, exists: true, readonly: [], no_default: [],
    password_sections: [], biochemical_sources: {}, chat_meme_glossary_count: 0 } as ConfigData
  const rawEntries: Entry[] = Object.entries(scenario.raw).map(([key, raw]) => [
    [enabledField, totalField, detailField].find(field => field.key === key)!, raw,
  ])
  const entries: Entry[] = scenario.draftDetail !== undefined ? [...rawEntries, [detailField, String(scenario.draftDetail)]]
    : rawEntries
  const draft = scenario.invalidDraft !== undefined ? editDraft(emptyDraft(), [...entries, [detailField, scenario.invalidDraft]])
    : editDraft(emptyDraft(), entries)
  function Settings() {
    const controls = renderControls({ data, fields: [enabledField, totalField, detailField], draft,
      memoStatus: useMemoCapacityStatus(false), updateField: vi.fn(), updateFields: vi.fn(), discardField: vi.fn(),
      setRestoreTarget: vi.fn(), previewCleanup: vi.fn(), locate: vi.fn() })
    return <>{controls(totalField)}{controls(detailField)}</>
  }
  expect(automaticKeys([detailField], draft, data)).toEqual(
    !scenario.disabled && scenario.draftDetail !== undefined && scenario.draftDetail !== scenario.detail
      ? [detailField.key] : [],
  )
  const markup = renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}><Settings /></QueryClientProvider>)
  const start = markup.indexOf('aria-label="其中高画质张数"')
  const control = markup.slice(start, start + 500)
  expect(control).toContain('value="' + (scenario.invalidDraft ?? scenario.draftDetail ?? scenario.detail) + '"')
  expect(control.includes('disabled=""')).toBe(scenario.disabled)
  expect(markup).toContain(scenario.message)
  const tip = markup.split('id="config-setting-vision.high_detail_images_per_request-help"')[1].split('</details>')[0]
  expect(tip).toContain('重启后生效')
  expect(tip.match(/重启/g)).toHaveLength(1)
  expect(tip).toMatch(/<details.*查看测试项.*查看单次附图上限.*取值范围 0–10 张/)
})

test('Model requirements distinguish a missing runtime model', () => {
  expect(modelRequirement('exploration.enabled')).toContain('未知')
  expect(modelRequirement('exploration.enabled', { applied_organs: [] } as unknown as ModelsView)).toContain('不可用')
})

test('Special numeric modes keep canonical values and validate non-contiguous ranges', () => {
  for (const [key, options] of Object.entries(modes)) {
    const field = { ...setting(key), schema: { type: 'number', minimum: -1, maximum: 3600 }, defaultValue: null }
    for (const raw of Object.keys(options.labels)) expect(parseConfigValue(field, raw).value).toEqual(raw ? Number(raw) : null)
    if (options.minimum) expect(parseConfigValue(field, String(options.minimum / 2)).error).toBeTruthy()
    if (options.minimum === 30) {
      for (const value of [0, 30, 65.025, 3600]) expect(parseConfigValue(field, String(value)).value).toBe(value)
      for (const value of [1, 29, 29.999, 3601]) expect(parseConfigValue(field, String(value)).error).toBeTruthy()
      expect(numericHint(field, '65.025')).toContain('分钟')
    }
  }
})

test.each<[string, SettingsRow[]]>([
  ['style_guard.policy_error_patterns', [String.raw`(?i)\btest\b`]],
  ['style_guard.rules', [{ name: '保留', pattern: '(.)', replacement: String.raw`\1`, enabled: false }]],
  ['speech_rules.groups', [{ name: '第一组', rules: [{ text: '短句', enabled: false }], casual: false }]],
  ['speech_rules.bindings', [{ scope: 'qzone', group: '第一组' }]],
  ['chinese_typo.blacklist', ['多字词', '字']],
  ['qzone.allowed_friend_account_ids', ['12345678901234567890']],
])('Round trip %s without a raw JSON editor', (key, rows) => {
  const field = setting(key)
  const raw = encodeRows(key, rows)
  const markup = renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}>
    <FieldControl field={field} raw={raw} isQQ={false} onChange={vi.fn()} />
  </QueryClientProvider>)
  expect(markup).toContain('添加')
  expect(markup).toContain('上移')
  expect(parseConfigValue(field, raw).value).toEqual(key === 'speech_rules.bindings' ? { qzone: '第一组' } : rows)
})

test('Incomplete or duplicate entries are retained as erroneous drafts', () => {
  const field = setting('speech_rules.bindings')
  const rows = [{ scope: 'qzone', group: '甲' }, { scope: 'qzone', group: '乙' }]
  expect(parseConfigValue(field, encodeRows(field.key, rows)).error).toContain('第 2 项')
  expect(parseConfigValue(setting('qzone.allowed_friend_account_ids'), '["01"]').error).toContain('第 1 项')
})

test('A disabled invalid draft is recoverable and cannot block the parent write', () => {
  const parent = { ...setting('vision.enabled', true), schema: { type: 'boolean' } }
  const child = setting('vision.max_images_per_request', 7)
  const fields = [parent, child]
  const data = { config: { vision: { enabled: true, max_images_per_request: 7 } }, schema: {},
    exists: true, readonly: [], no_default: [], password_sections: [], biochemical_sources: {}, chat_meme_glossary_count: 0 }
  const draft = editDraft(emptyDraft(), [[child, '-2'], [parent, false]])
  expect(automaticKeys(fields, draft, data)).toEqual([parent.key])
  expect(draft.errors[child.key]).toBeTruthy()
  const recovered = editDraft(removeFields(draft, [child.key]), [[parent, true]])
  expect(recovered.errors).toEqual({})
  expect(recovered.raw).toEqual({})
  expect(child.original).toBe(7)
})

test('纯文本等待可在无视觉模型或关闭直接看图时编辑，校验小数范围并展示重启差异', () => {
  const key = 'vision.text_image_wait_seconds'
  const title = '纯文本识图等待上限（秒）'
  const field: ConfigField = { ...setting(key, 0.25), tab: 'vision', title,
    effect: 'restart', schema: { type: 'number', minimum: 0, maximum: 5 }, defaultValue: 2 }
  const data = { config: { vision: { enabled: false, background_descriptions: false, [field.field]: 0.25 } },
    pending_runtime: { [key]: 2 }, schema: {}, exists: true, readonly: [], no_default: [],
    password_sections: [], biochemical_sources: {}, chat_meme_glossary_count: 0 }
  for (const value of ['0', '0.01', '5']) expect(parseConfigValue(field, value)).toEqual({ value: Number(value) })
  for (const value of ['-0.01', '5.01', 'NaN', 'Infinity', 'true']) expect(parseConfigValue(field, value)).toHaveProperty('error')
  expect(numericHint(field, '0')).toContain('不等待')
  const draft = editDraft(emptyDraft(), [[field, '0']])
  expect(configDependencyReason(field, data, draft.raw)).toBeUndefined()
  expect(automaticKeys([field], draft, data)).toEqual([key])
  expect(draft.values[key]).toBe(0)
  expect(removeFields(draft, [key]).values).toEqual({})
  function SavedControl() {
    return renderControls({ data, fields: [field], draft: emptyDraft(), memoStatus: useMemoCapacityStatus(false),
      updateField: vi.fn(), updateFields: vi.fn(), discardField: vi.fn(), setRestoreTarget: vi.fn(),
      previewCleanup: vi.fn(), locate: vi.fn(), models: { applied_organs: [] } as unknown as ModelsView })(field)
  }
  const html = renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}><SavedControl /></QueryClientProvider>)
  expect(html).toContain(`恢复${title}默认值`)
  expect(html).toContain('缺少视觉模型')
  expect(html).toContain('每轮共用一次等待')
  expect(html).toMatch(/待重启，查看差异.*当前运行值为 2.*已保存值为 0.25/)
  expect(html).toContain('type="number"')
  expect(html).toContain('step="any"')
  expect(html).not.toContain('disabled=')
})

const imageSwitches = [
  ['vision.similar_caption_hints', '参考相似图片说明', '缺少图片嵌入模型', '只作未确认的提示'],
  ['vision.continue_recognition_on_switch', '切换会话后继续识图', '缺少视觉模型', '串行调用时始终优先处理前台请求'],
]

test.each(imageSwitches)('%s 可独立保存和撤销，直传为零和后台说明关闭时仍可编辑', (key, title) => {
  const field = { ...setting(key, true), title, schema: { type: 'boolean' }, defaultValue: true }
  const data = { config: { vision: { enabled: false, max_images_per_request: 0, background_descriptions: false } },
    schema: {}, exists: true, readonly: [], no_default: [], password_sections: [], biochemical_sources: {}, chat_meme_glossary_count: 0 }
  const draft = editDraft(emptyDraft(), [[field, false]])
  const dependencyReason = configDependencyReason(field, data, draft.raw)
  expect(dependencyReason).toBeUndefined()
  const markup = renderToStaticMarkup(<FieldControl field={field} raw={draft.raw[key]} isQQ={false}
    dependencyReason={dependencyReason} onChange={vi.fn()} />)
  expect(markup).not.toContain('disabled=""')
  expect(markup).not.toContain('checked=""')
  expect(automaticKeys([field], draft, data)).toEqual([key])
  expect(draft.values[key]).toBe(false)
  expect(removeFields(draft, [key]).values).toEqual({})
})

test.each(imageSwitches)('%s 缺少模型时显示待重启的差异，保留开关和恢复默认值操作', (key, title, reason, hint) => {
  const field: ConfigField = { ...setting(key, false), tab: 'vision', title,
    effect: 'restart', schema: { type: 'boolean' }, defaultValue: true }
  function SavedControl() {
    const data = { config: { vision: { [field.field]: false } }, pending_runtime: { [key]: true },
      schema: {}, exists: true, readonly: [], no_default: [], password_sections: [], biochemical_sources: {}, chat_meme_glossary_count: 0 }
    return renderControls({ data, fields: [field], draft: emptyDraft(), memoStatus: useMemoCapacityStatus(false),
      updateField: vi.fn(), updateFields: vi.fn(), discardField: vi.fn(), setRestoreTarget: vi.fn(),
      previewCleanup: vi.fn(), locate: vi.fn(), models: { applied_organs: [] } as unknown as ModelsView })(field)
  }
  const html = renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}><SavedControl /></QueryClientProvider>)
  expect(html).toContain(`恢复${title}默认值`)
  expect(html).toContain(reason)
  expect(html).toContain(hint)
  expect(html).toMatch(/待重启，查看差异.*当前运行值为 开启.*已保存值为 关闭/)
  expect(html).not.toMatch(/disabled=|checked=/)
})

test('Correction delay renders a text range input with example placeholder', () => {
  const field = { ...setting('chinese_typo.correction_delay_seconds', '1.5-3'),
    schema: { type: 'string' }, defaultValue: '1.5-3' } as ConfigField
  const markup = renderToStaticMarkup(<FieldControl field={field} raw={undefined} isQQ={false} onChange={vi.fn()} />)
  expect(markup).toContain('type="text"')
  expect(markup).toContain('placeholder="例如 1.5-3"')
  expect(markup).toContain('value="1.5-3"')
})
