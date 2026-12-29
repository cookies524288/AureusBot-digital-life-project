import { Select } from '../../ui'
import type { ModelsView } from '../models/models-data'
import type { ConfigField } from './config-data'

type Values = Record<string, unknown>
type Update = [ConfigField, string | boolean]
type Read = (key: string) => unknown

const recall = 'memory.recall_enabled'
const automatic = 'memory.heuristic_recall_enabled'
const maintenance = 'language.cleanup_enabled'
const mode = 'language.curation_mode'

function reader(fields: ConfigField[], changes: Values): Read {
  return key => Object.hasOwn(changes, key) ? changes[key] : fields.find(field => field.key === key)?.original
}

export function recallMode(read: Read) {
  return read(recall) ? read(automatic) ? 'natural' : 'explicit' : read(automatic) ? 'custom' : 'off'
}

export function memorySelection(key: string, choice: string): [string, string | boolean][] {
  if (key === recall) return [[recall, choice !== 'off'], [automatic, choice === 'natural']]
  return choice === 'off' ? [[maintenance, false]] : [[maintenance, true], [mode, choice]]
}

export function memoryControl(field: ConfigField, id: string, fields: ConfigField[], values: Values,
  update: (entries: Update[]) => void) {
  if (field.key !== recall && field.key !== mode) return
  const other = fields.find(item => item.key === (field.key === recall ? automatic : maintenance))
  if (!other || other.readonly) return
  const read = reader(fields, values)
  const choice = field.key === recall ? recallMode(read) : read(maintenance) ? String(read(mode)) : 'off'
  const options = field.key === recall
    ? { natural: '自然联想', explicit: '需要时查询', off: '回复时不检索', custom: '仅保留自动画像' }
    : { off: '关闭定期整理', ...field.choiceLabels }
  return <Select id={id} aria-label={field.title} aria-describedby={id + '-hint'} value={choice}
    onChange={event => update(memorySelection(field.key, event.target.value).map(([key, value]) =>
      [key === field.key ? field : other, value]))}
    options={Object.entries(options).map(([value, label]) => ({ value, label, disabled: value === 'custom' }))} />
}

function acquisitionStatus(key: string, read: Read, models?: ModelsView) {
  if (!read('memory.enabled')) return '记忆索引已关闭，暂停新增图片记忆。'
  if (!read('memory.image_write_enabled')) return '已停止记录新图片，保留现有图片记忆。'
  if (key === 'memory.image_write_enabled') return '只在允许学习的会话中记录新图片。'
  if (key === 'memory.image_local_compensation_enabled') {
    return read(key) ? '在本机核对稍后到达的说明，无额外模型调用。' : '暂停补充关联，也不调用模型复核。'
  }
  if (key === 'memory.image_paid_compensation_enabled') {
    if (!read(key)) return '不额外调用模型复核。'
    if (!read('memory.image_local_compensation_enabled')) return '本机补充已关闭，暂停模型复核。'
    if (!read('memory.consolidation_enabled') || !read('memory.consolidation_extract_enabled')) return '后台整理或要点提取已关闭，暂停模型复核。'
    if (!models?.applied_organs) return '暂时无法确认总结模型是否可用。'
    if (!models.applied_organs.includes('summarizer')) return '缺少总结模型，暂停模型复核。'
    return '经过授权且预算充足时可复核新消息，可能产生费用。'
  }
  return read(key) ? '满足会话权限和其他图片记录条件时可新增。' : '暂停新增这类图片记忆，保留现有记录。'
}

function imageReadStatus(key: string, read: Read) {
  if (!read('memory.enabled') || !read(recall)) return '记忆索引或回复记忆检索已关闭，无法查找图片记忆。'
  if (!read('memory.image_recall_enabled')) return '已停用图片记忆查找，可继续管理已有记录。'
  if (key === 'memory.image_recall_enabled') return '可在授权范围内查找图片记忆。'
  if (/image_(auto_recall|result_limit|sticker_auto|planner_chars|replyer)/.test(key)) {
    if (!read(automatic) || !read('memory.image_auto_recall_enabled')) return '图片自动联想已关闭，主动查图单独控制。'
    if (read('memory.image_planner_chars') === 0) return '规划器字数为零，本轮不提供自动联想。'
    if (key.includes('replyer') && (!read('memory.image_replyer_enabled') || read('memory.image_replyer_chars') === 0))
      return '不向回复器提供自动联想。'
  }
  if (key.startsWith('memory.image_similarity_')) {
    if (!read('memory.image_similar_recall_enabled')) return '相似图联想已关闭，保留分数设置。'
    const [low, middle, high] = ['explicit', 'context', 'high'].map(part => Number(read('memory.image_similarity_' + part)))
    return low < middle && middle < high ? `最低分依次为 ${low}、${middle}、${high}。` : '明确查找、需佐证、高度相似的最低分必须依次升高。'
  }
  if (key.endsWith('_enabled')) return read(key) ? '已开启。' : '已关闭。'
  return `设置上限为 ${read(key)}。`
}

export function memoryStatus(key: string, read: Read, models?: ModelsView) {
  const organs = models?.applied_organs
  switch (key) {
    case 'heartbeat.working_memory_capacity':
      return '同一次浏览的同帖内容每五条一组。软清除会清空共享的近期经历，并按容量数值隐藏发起会话中最近的聊天原件。容量为 50 组时，最多隐藏 50 条收发消息。滚动摘要会保留。'
    case 'heartbeat.working_memory_retain':
      return '保留近期经历组数须小于短期记忆容量。保留组会优先进入上下文。'
    case 'heartbeat.remember_action_outcomes':
      return (read(key) ? '记录新的行动结果，可能增加摘要调用次数。' : '停止记入新的行动结果，保留已有记录。') + '重启后生效。'
    case 'heartbeat.working_memory_summary_max_chars':
      return '硬清除会在软清除的基础上同时清空滚动摘要。两种清除都保留历史记录和长期记忆。'
    case 'memory.record_lived_episodes':
      return (!read('memory.enabled') ? '记忆索引已关闭。' : read(key) ? '记录新的亲历事件。' : '保留已有亲历事件，停止新增。') +
        '重启后生效。是否在回复时查找由长期记忆召回模式单独控制。'
    case 'memory.image_write_enabled':
    case 'memory.image_self_enabled':
    case 'memory.image_stickers_enabled':
    case 'memory.image_forwards_enabled':
    case 'memory.image_local_compensation_enabled':
    case 'memory.image_paid_compensation_enabled':
      return acquisitionStatus(key, read, models)
    case recall: {
      const search = !read('memory.enabled') ? '记忆索引已关闭，无法检索。'
        : !read(recall) ? '不查长期记忆。'
          : read(automatic) ? '可自动查找相关记忆。' : '仅明确的回忆提示或工具请求可触发查找。'
      const profiles = read('people.history_in_reply_enabled') && read(automatic) && Number(read('memory.heuristic_profile_max_results')) > 0
      return search + (profiles ? '可另附已认识发送者的简略画像。' : '暂不自动附发送者简略画像。')
    }
    case mode: {
      if (!read(maintenance)) return '已停止定期整理。保留原整理方式，现有条目不变。'
      if (models?.language_curation_enabled === false) return read(mode) === 'exact'
        ? '配置文件已停用扩展检查，仅合并完全重复项。' : '配置文件已停用扩展检查，此模式不执行整理。'
      if (models?.language_curation_enabled === undefined) return '无法确认配置文件是否允许扩展检查。'
      if (read(mode) === 'report') return '只生成建议，不合并或停用条目。'
      if (read(mode) === 'exact') return '仅合并完全相同的表达与黑话，保留原件，其他问题只建议。'
      return '可合并相似表达、停用不合人设的条目，复核黑话和整理表情。保留人工维护的内容。'
    }
    case 'language.expression_selector_enabled': {
      if (!read('language.recall_enabled')) return '已关闭习得语言检索。'
      if (!organs || models?.expression_rerank_enabled === undefined || models.local_expression_embedding === undefined) return '无法确认模型是否可用。'
      if (!models.local_expression_embedding) return '缺少本机文本嵌入模型，使用普通候选。'
      const rank = models.expression_rerank_enabled && organs.includes('reranker')
      if (rank && !read(key)) return '重排序成功时按最低相关度筛选，不额外调用快速模型。'
      if (!organs.includes('fast_model')) return '缺少快速模型，取前 5 条候选。'
      return (rank ? '重排序后' : '当前无可用的重排序，仍') + '会尝试调用快速模型选取 0–5 条表达，可能产生费用。'
    }
    case 'vision.enabled': {
      if (!read(key) || !read('vision.max_images_per_request')) return '未启用图片直传。'
      if (!models?.applied_vision_organs) return '暂时无法确认接管模型的看图能力。'
      const names = [models.applied_vision_organs.includes('planner') && '规划器',
        models.applied_vision_organs.includes('replyer') && '回复器'].filter(Boolean)
      return names.length ? names.join('、') + '可接收普通图片和缺少画面说明的表情包，发送给外部模型可能产生费用。' : '规划器和回复器均缺少可看图的接管模型。'
    }
    case 'vision.background_descriptions':
      if (!read(key)) return '已关闭后台图片说明。'
      if (!organs) return '无法确认图片说明模型是否可用。'
      return organs.includes('vlm') ? '可额外调用视觉模型生成图片说明，可能产生费用。' : '缺少生成图片说明的视觉模型。'
    case 'vision.similar_caption_hints':
      if (!read(key)) return '已关闭普通图片的相似提示。'
      if (!organs) return '无法确认图片嵌入模型是否可用。'
      return organs.includes('image_embedding') ? '可查找相似图片，结果会标注为未确认。调用图片嵌入模型可能产生费用。' : '缺少图片嵌入模型，暂时无法提供相似提示。'
    case 'vision.text_image_wait_seconds': {
      const seconds = read(key)
      if (seconds === 0) return '不等待识图，发送前仍会读取已有说明。'
      if (!organs) return '暂时无法确认视觉模型是否可用。'
      if (!organs.includes('vlm')) return '缺少视觉模型，暂不等待识图，保留等待上限。'
      if (read('safety.max_concurrent_organ_calls') === 1) return '串行调用优先处理前台请求，暂不等待识图，保留等待上限。'
      return `纯文本规划和回复每轮合计最多等待 ${seconds} 秒。`
    }
    case 'vision.continue_recognition_on_switch':
      if (!read(key)) return '切换会话后取消原会话的识图任务。'
      if (!organs) return '暂时无法确认视觉模型是否可用。'
      if (!organs.includes('vlm')) return '缺少视觉模型，保留继续识图的设置。'
      if (read('safety.max_concurrent_organ_calls') === 1) return '串行调用优先处理前台请求，思考结束后才能识图，保留继续识图的设置。'
      return '切换会话后仍可完成已接收的识图任务，调用视觉模型可能产生费用。'
    default:
      if (key.startsWith('memory.image_')) return imageReadStatus(key, read)
  }
}

export function memoryDescription(key: string, fields: ConfigField[], values: Values, pending?: Values, models?: ModelsView) {
  if (key === 'heartbeat.planner_context_max_tokens') {
    const active = models?.applied_planner_context
    if (!active) return '当前运行的规划目标未知。'
    const limit = active.limit === null ? '未确定输入上限' : `输入上限为 ${active.limit} Token`
    return `当前生效的规划目标为 ${active.target} Token，${limit}。`
  }
  const planned = memoryStatus(key, reader(fields, values), models)
  if (!planned) return
  const active = memoryStatus(key, reader(fields, pending ?? {}), models)
  return '设置效果：' + planned + (active !== planned ? ' 当前运行：' + active : '')
}
