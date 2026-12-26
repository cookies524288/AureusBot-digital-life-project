import { expect, test } from 'vitest'
import type { ModelsView } from '../models/models-data'
import { memoryDescription, memorySelection, memoryStatus, recallMode } from './memory-settings'
import { scenarioFor } from './destinations'
import { modes } from './value-modes'
import type { ConfigField } from './config-data'

const recall = 'memory.recall_enabled'
const automatic = 'memory.heuristic_recall_enabled'
const maintenance = 'language.cleanup_enabled'
const mode = 'language.curation_mode'
const selector = 'language.expression_selector_enabled'
const vision = 'vision.enabled'
const captions = 'vision.background_descriptions'
const hints = 'vision.similar_caption_hints'
const values = (record: Record<string, unknown>) => (key: string) => record[key]
const runtime = (models: Partial<ModelsView>) => models as ModelsView

test.each(['heuristic_topic_enabled', 'replyer_automatic_facts_enabled', 'heuristic_impression_window', 'heuristic_impression_min_interval_seconds'])('话题、回复与印象参数 %s 归入长期记忆召回', name => {
  const field = { key: 'memory.' + name, tab: 'memory', field: name } as ConfigField
  expect(scenarioFor(field)).toEqual({ destination: 'memory', group: '长期记忆召回', advanced: true })
})

test.each(['conversation_batch', 'consolidation_attempt_limit', 'consolidation_min_interval_seconds', 'person_fact_writeback_enabled', 'semantic_deduplication_enabled', 'conversation_episodes_enabled'])('整理参数 %s 归入整理与强化', name => {
  const field = { key: 'memory.' + name, tab: 'memory', field: name } as ConfigField
  expect(scenarioFor(field)).toEqual({ destination: 'memory', group: '整理与强化', advanced: true })
})

test.each([
  ['heartbeat.working_memory_capacity', '短期记忆 · 近期经历', '软清除'],
  ['heartbeat.working_memory_retain', '短期记忆 · 近期经历', '小于'],
  ['heartbeat.remember_action_outcomes', '短期记忆 · 近期经历', '摘要调用'],
  ['heartbeat.working_memory_summary_max_chars', '中期记忆 · 滚动摘要', '硬清除'],
  ['memory.record_lived_episodes', '长期记忆 · 亲历事件', '单独控制'],
])('分层记忆设置 %s 有对应分组和说明', (key, group, description) => {
  const [tab, name] = key.split('.')
  const field = { key, tab, field: name, original: false } as ConfigField
  expect(scenarioFor(field)).toEqual({ destination: 'memory', group, advanced: false })
  expect(memoryDescription(key, [field], { [key]: true })).toContain(description)
})

test('规划上下文的自动模式独立显示当前接管的模型预算', () => {
  const key = 'heartbeat.planner_context_max_tokens'
  const field = { key, tab: 'heartbeat', field: 'planner_context_max_tokens', original: 0 } as ConfigField
  expect(scenarioFor(field)).toEqual({ destination: 'memory', group: '当前对话上下文', advanced: false })
  expect(modes[key].labels[0]).toBe('自动')
  const describe = (limit: number | null) => memoryDescription(key, [field], { [key]: 4000 }, { [key]: 0 },
    runtime({ applied_planner_context: { target: 12000, limit } }))
  expect(describe(32000)).toContain('12000 Token，输入上限为 32000 Token')
  expect(describe(null)).toContain('未确定输入上限')
  expect(memoryDescription(key, [field], {})).toContain('未知')
})

test('长期检索预设仅写两项，保留独立画像和自定义状态', () => {
  for (const choice of ['natural', 'explicit', 'off']) {
    const updates = Object.fromEntries(memorySelection(recall, choice))
    expect(Object.keys(updates)).toEqual([recall, automatic])
    expect(recallMode(values(updates))).toBe(choice)
  }
  const custom = { [recall]: false, [automatic]: true, 'memory.enabled': true,
    'people.history_in_reply_enabled': true, 'memory.heuristic_profile_max_results': 2 }
  expect(recallMode(values(custom))).toBe('custom')
  expect(memoryStatus(recall, values(custom))).toContain('可另附')
  expect(memoryStatus(recall, values({ ...custom, 'memory.heuristic_profile_max_results': 0 }))).toContain('暂不自动附')
  expect(memoryStatus(recall, values({ ...custom, [recall]: true, 'memory.enabled': false }))).toContain('无法检索')
})

test('关闭定期整理保留模式，配置文件限制下仅完全重复项可以合并', () => {
  expect(memorySelection(mode, 'off')).toEqual([[maintenance, false]])
  for (const choice of ['report', 'exact', 'apply']) {
    const updates = Object.fromEntries(memorySelection(mode, choice))
    expect(updates).toEqual({ [maintenance]: true, [mode]: choice })
    expect(memoryStatus(mode, values(updates), runtime({ language_curation_enabled: false })))
      .toContain(choice === 'exact' ? '仅合并' : '不执行整理')
    expect(memoryStatus(mode, values(updates), runtime({ language_curation_enabled: true })))
      .toContain(choice === 'report' ? '只生成建议' : choice === 'exact' ? '完全相同' : '停用')
  }
})

test('终选关闭仍可能调用快速模型，重排序成功时才应用阈值', () => {
  const read = values({ 'language.recall_enabled': true, [selector]: false })
  const models = { applied_organs: ['fast_model'], local_expression_embedding: true, expression_rerank_enabled: true }
  expect(memoryStatus(selector, read, runtime(models))).toContain('仍会尝试调用快速模型')
  models.applied_organs.push('reranker')
  expect(memoryStatus(selector, read, runtime(models))).toContain('按最低相关度')
  expect(memoryStatus(selector, read, runtime({ ...models, local_expression_embedding: false }))).toContain('普通候选')
})

test('普通图片直传、附图数量和后台说明分别判断', () => {
  const read = (count: number) => values({ [vision]: true, [captions]: true, 'vision.max_images_per_request': count })
  const models = runtime({ applied_vision_organs: ['replyer'], applied_organs: ['vlm'] })
  expect(memoryStatus(vision, read(0), models)).toContain('未启用')
  expect(memoryStatus(captions, read(0), models)).toContain('额外调用')
  expect(memoryStatus(vision, read(2), models)).toContain('回复器可接收')
  expect(memoryStatus(vision, read(2), runtime({ applied_vision_organs: [] }))).toContain('缺少')
  expect(memoryStatus(captions, read(2), runtime({ applied_organs: [] }))).toContain('缺少')
})

test('相似提示单独显示能力、已保存偏好和当前运行状态', () => {
  const field = { key: hints, tab: 'vision', field: 'similar_caption_hints', original: false } as ConfigField
  expect(scenarioFor(field)).toEqual({ destination: 'pictures', group: '查看和描述图片', advanced: false })
  const enabled = values({ [hints]: true, [vision]: false, [captions]: false })
  const available = runtime({ applied_organs: ['image_embedding'] })
  expect(memoryStatus(hints, enabled, available)).toContain('未确认')
  expect(memoryStatus(hints, enabled, runtime({ applied_organs: ['vlm'] }))).toContain('缺少图片嵌入模型')
  expect(memoryStatus(hints, enabled)).toContain('无法确认')
  expect(memoryDescription(hints, [field], {}, { [hints]: true }, available)).toMatch(/已关闭.*当前运行.*可查找相似图片/)
  expect(memoryDescription(hints, [field], {}, {}, available)).not.toContain('当前运行')
})

test('纯文本等待位于图片高级设置，按已保存与运行中的模型并发数说明效果', () => {
  const key = 'vision.text_image_wait_seconds'
  const permits = 'safety.max_concurrent_organ_calls'
  const field = { key, tab: 'vision', field: 'text_image_wait_seconds', original: 2 } as ConfigField
  const fields = [field, { key: permits, original: 2 } as ConfigField]
  const enabled = values({ [key]: 0.25, [vision]: false, [captions]: false, [permits]: 2 })
  const available = runtime({ applied_organs: ['vlm'] })
  expect(scenarioFor(field)).toEqual({ destination: 'pictures', group: '查看和描述图片', advanced: true })
  expect(memoryStatus(key, enabled, available)).toContain('每轮合计最多等待 0.25 秒')
  expect(memoryStatus(key, enabled, runtime({ applied_organs: [] }))).toMatch(/缺少视觉模型.*暂不等待.*保留/)
  expect(memoryStatus(key, enabled)).toContain('无法确认')
  expect(memoryDescription(key, fields, {}, { [permits]: 1 }, available)).toMatch(/2 秒.*当前运行.*串行调用.*暂不等待.*保留/)
  expect(memoryDescription(key, fields, { [key]: 0 }, {}, available)).toMatch(/不等待识图.*已有说明.*当前运行.*2 秒/)
})

test('切换后继续识图保留偏好，串行调用根据当前并发限制说明前台优先', () => {
  const key = 'vision.continue_recognition_on_switch'
  const permits = 'safety.max_concurrent_organ_calls'
  const field = { key, tab: 'vision', field: 'continue_recognition_on_switch', original: true } as ConfigField
  expect(scenarioFor(field)).toEqual({ destination: 'pictures', group: '查看和描述图片', advanced: false })
  const enabled = values({ [key]: true, [vision]: false, [captions]: false, [permits]: 2 })
  const available = runtime({ applied_organs: ['vlm'] })
  expect(memoryStatus(key, enabled, available)).toContain('仍可完成')
  expect(memoryStatus(key, enabled, runtime({ applied_organs: [] }))).toMatch(/缺少视觉模型.*保留/)
  expect(memoryStatus(key, enabled)).toContain('无法确认')
  const fields = [field, { key: permits, original: 2 } as ConfigField]
  expect(memoryDescription(key, fields, {}, { [permits]: 1 }, available)).toMatch(/仍可完成.*当前运行.*串行调用优先处理前台请求/)
  expect(memoryDescription(key, fields, { [key]: false }, {}, available)).toMatch(/取消原会话.*当前运行.*仍可完成/)
})
