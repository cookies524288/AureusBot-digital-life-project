import { configSection, type ConfigData } from './config-data'
import type { ModelsView } from '../models/models-data'

type Values = Record<string, unknown>

export function audience(values: Values) {
  if (!values.enabled) return '主动联系已关闭，仍可浏览和回复来信。'
  return `可考虑联系：${['符合条件的维护员', values.allow_friends && '高好感好友', values.allow_groups && '获准的群聊'].filter(Boolean).join('、')}。还需会话允许自动回复，并满足时机和额度限制。`
}

export function explorationStatus(interests: Values, exploration: Values, models?: ModelsView) {
  if (!interests.enabled) return '请先开启兴趣管理。'
  if (!exploration.enabled) return '仅管理兴趣，未开启自主探索。'
  if (exploration.search_provider !== 'searxng') return '没有选择搜索服务。模型自带联网搜索不能替代此项。'
  if (!String(exploration.search_endpoint ?? '').trim()) return '尚未填写搜索服务地址。'
  if (!models?.applied_organs) return '总结模型运行状态未知。'
  if (!models.applied_organs.includes('summarizer')) return '缺少已接管的总结模型。'
  return '已配置搜索服务和总结模型。空闲时才会尝试，受精力、间隔和每日额度限制，尚未测试外部连接。'
}

export function activityDescription(key: string, data: ConfigData, draft: Values, models?: ModelsView) {
  if (!['initiative.enabled', 'exploration.enabled', 'time.timezone'].includes(key)) return
  const read = (name: string, changes: Values) => {
    const values = { ...configSection(data.config, name) }
    for (const [key, value] of Object.entries(changes)) {
      if (key.startsWith(name + '.')) values[key.slice(name.length + 1)] = value
    }
    return values
  }
  function describe(changes: Values) {
    if (key === 'initiative.enabled') return audience(read('initiative', changes))
    if (key === 'exploration.enabled') return explorationStatus(read('interests', changes), read('exploration', changes), models)
    const time = read('time', changes)
    const body = read('body', changes)
    return `${time.timezone ?? '跟随运行 Aureus 的电脑'}，当地 ${time.day_start_hour} 点换日。${body.sleep_enabled
      ? `夜间从 ${body.night_start_hour} 点到 ${body.night_end_hour} 点。` : '未启用夜间作息。'}`
  }
  const planned = describe(draft)
  const running = data.pending_runtime ? describe(data.pending_runtime) : undefined
  return `设置效果：${planned}${running && running !== planned ? ` 当前运行：${running}` : ''}`
}
