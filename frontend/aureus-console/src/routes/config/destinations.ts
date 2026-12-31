import { fontField, type ConfigField } from './config-data'
import { configSections } from './fields'
import { qqGroups } from './qq-fields'
import { settingHints } from './setting-hints'

export const destinations = [
  ['basics', '基础设置', '调整外观、时区、作息和数据保留期限'],
  ['chat', '聊天与回复', '设置回复时机、说话方式和消息审核规则'],
  ['initiative', '主动行为', '设置主动联系、探索分享和记事规则'],
  ['memory', '记忆与学习', '设置如何回忆、记录人物和学习表达'],
  ['body', '身体与情绪', '调节精力、疲劳和情绪反应'],
  ['pictures', '图片与表情', '设置如何识别图片、收集和发送表情'],
  ['platforms', '平台与权限', '管理维护员账号、QQ 空间和网页登录权限'],
  ['models', '模型与用量', '设置模型分工、服务商和调用限制'],
  ['advanced', '高级设置', '管理后台运行、工具权限和系统维护'],
] as const
export type Destination = typeof destinations[number][0]
type Placement = { destination: Destination; group: string; advanced: boolean }
const place = (destination: Destination, group: string, advanced = false): Placement => ({ destination, group, advanced })

export function isPlatformField(field: ConfigField) {
  return ['qq', 'qzone'].includes(field.tab) || (field.tab === 'heartbeat' && ['scope', 'actions'].includes(field.group))
}

export function scenarioFor(field: ConfigField): Placement {
  const { key, tab, field: name } = field
  if (isPlatformField(field)) return place('platforms', qqGroups.find(([key]) => key === field.group)?.[1] ?? 'QQ 设置',
    field.readonly || /(_probability|_cooldown_seconds|_min_text_length|_per_day)$/.test(name))
  if (field.readonly) return place('advanced', '只读诊断', true)
  if (tab === 'time' || tab === 'body' && /^(sleep_|night_)/.test(name)) return place('basics', '时区与作息', name === 'night_tick_interval_seconds')
  if (tab === 'snapshots' || tab === 'body' && name.startsWith('sample_')) return place('basics', '数据保留', name === 'sample_interval_seconds' || name === 'max_total_megabytes')
  if (tab === 'initiative') {
    if (name.startsWith('share_')) return place('initiative', '兴趣、探索与分享')
    if (/^(group_|allow_groups)/.test(name)) return place('initiative', '主动参与群聊', name !== 'allow_groups')
    if (/^(allow_friends|friend_|max_interval|answer_window|give_up)/.test(name)) return place('initiative', '主动私聊', name !== 'allow_friends')
    return place('initiative', '主动联系频率', name === 'skip_cooldown_minutes')
  }
  if (tab === 'exploration' || tab === 'interests') return place('initiative', '兴趣、探索与分享', name !== 'enabled')
  if (tab === 'agenda' || /^(thoughts_|memos_|chat_reminders_|chat_rechecks_)/.test(name)) return place('initiative', '提醒、承诺、念头与备忘录', !name.endsWith('enabled'))
  if (tab === 'emoji') {
    if (/^(qq_emoji_(play|duel)|qq_repeat)/.test(name)) return place('pictures', '复读与斗图', !/(_enabled|cooldown_seconds)$/.test(name))
    if (/^qq_emoji_(collection|maintenance|registration|review|visual|replacement|inbound|image_similarity)/.test(name)) return place('pictures', '收集、识别与登记', !/(collection_enabled|registration_limit|review_auto_register|visual_enabled)$/.test(name))
    return place('pictures', '发送频率与补图', !/^(qq_emoji_(cooldown_seconds|selection_enabled|followup_enabled|followup_cooldown_seconds))$/.test(name))
  }
  if (tab === 'vision' || name.startsWith('emoji_selection_')) {
    const switches = ['enabled', 'background_descriptions', 'similar_caption_hints', 'continue_recognition_on_switch']
    return place('pictures', '查看和描述图片', !switches.includes(name))
  }
  if (tab === 'safety') {
    if (['monthly_token_limit', 'max_concurrent_organ_calls'].includes(name)) return place('models', '全站用量与并发', name === 'max_concurrent_organ_calls')
    if (name === 'model_test_calls_per_minute') return place('models', '模型测试频率', true)
    return place('models', '器官调用保护', !['max_calls_per_minute', 'runaway_guard_enabled'].includes(name))
  }
  if (tab === 'web') return /^(loop_|inbound_|incremental_)/.test(name) ? place('advanced', '网页诊断', true) : place('platforms', '网页登录与保护', name.startsWith('login_'))
  if (tab === 'body') {
    if (name.startsWith('fatigue_')) return place('body', '聊天疲劳', name !== 'fatigue_enabled')
    if (/^(stress_|flow_|boredom_)/.test(name)) return place('body', '压力、专注与无聊', !name.endsWith('_enabled'))
    return place('body', '精力与身体状态', !['energy_enabled', 'state_in_prompt_enabled'].includes(name))
  }
  if (['hormones', 'empathy', 'mood', 'feedback', 'judge'].includes(tab)) return place('body', tab === 'feedback' ? '行动反馈' : '情绪反应与共情', name !== 'enabled')
  if (key === 'memory.record_lived_episodes') return place('memory', '长期记忆 · 亲历事件')
  if (tab === 'memory' && name.startsWith('image_')) {
    const recording = /^image_(write|self|stickers|forwards|local_compensation|paid_compensation)_enabled$/.test(name)
    return place('memory', recording ? '长期记忆 · 图片记录' : '长期记忆 · 图片召回',
      !['image_write_enabled', 'image_recall_enabled', 'image_auto_recall_enabled'].includes(name))
  }
  if (tab === 'memory') return place('memory', /^(conversation_batch|conversation_episodes|consolidation|person_fact_writeback|semantic_deduplication|reinforcement)/.test(name) ? '整理与强化' : '长期记忆召回', !['enabled', 'recall_enabled', 'consolidation_enabled'].includes(name))
  if (tab === 'language') return place('memory', '表达与黑话', !['recall_enabled', 'curation_mode'].includes(name))
  if (tab === 'indexing') return place('memory', '后台索引', name !== 'auto_build_enabled')
  if (tab === 'people') return place('memory', '人物资料与好感', !['history_in_reply_enabled', 'affinity_enabled'].includes(name))
  if (tab === 'diary' || tab === 'persona_growth' || name.includes('reflection')) return place('memory', '反思、日记与成长', !/(enabled|write_after_hour|include_reflection)$/.test(name))
  if (tab === 'chinese_typo') return place('chat', '错别字与纠错', !['enabled', 'error_rate'].includes(name))
  if (tab === 'style_guard' || tab === 'speech_rules') return place('chat', '发言规则与文字整理', /^(rules|policy_error_patterns|max_replace_per_rule|bindings|strip_markdown_in_casual_chat|clean_ai_tropes)$/.test(name))
  if (tab === 'attention_drift') return place('chat', '表达风格', name !== 'enabled')
  if (tab === 'heartbeat') {
    if (/^(typing_|split_|short_reply|max_reply|stop_segments|incomplete_reply)/.test(name)) return place('chat', '回复速度与分段', !/^(typing_delay_enabled|typing_speed_multiplier|split_reply_enabled)$/.test(name))
    if (/^(planner_message|planner_steering|message_debounce|inbox_|priority_|mention_|conversation_affinity)/.test(name)) return place('chat', '等待来信与打断', !/^(message_debounce_mode|mention_pull_enabled|inbox_read_limit)$/.test(name))
    if (/^(quote_|reply_review_|fact_boundary_)/.test(name)) return place('chat', '引用与审核', !name.endsWith('_enabled') && name !== 'reply_review_max_vetoes')
    if (/^(associative_|impulse_|lobby_|unified_lobby_)/.test(name)) return place('initiative', '空闲时的行动', name !== 'associative_thoughts_enabled')
    if (name === 'planner_context_max_tokens') return place('memory', '当前对话上下文')
    if (['working_memory_capacity', 'working_memory_retain', 'remember_action_outcomes'].includes(name)) return place('memory', '短期记忆 · 近期经历')
    if (name === 'working_memory_summary_max_chars') return place('memory', '中期记忆 · 滚动摘要')
    if (/^(working_memory_|recent_message|saving_message|low_message)/.test(name)) return place('memory', '当前对话上下文', true)
    if (name.startsWith('chat_')) return place('chat', '聊天工具', true)
    if (name.startsWith('planner_subagent_')) return place('advanced', '委派任务')
    if (name.startsWith('planner_')) return place('advanced', '规划工具与调用上限', true)
    return place('advanced', '后台调度')
  }
  return place('advanced', key === 'log_level' ? '日志与诊断' : '其他运行设置')
}

export const editors = [
  ['platforms', '维护员账号与授权', '/persona', 'owner-accounts', '维护员账户 维护员帐号 维护员权限 谁是维护员 账号绑定 人设 维护员账号 owner_grants'],
  ['platforms', '会话权限与群管理', '/inbox', '', '群管理 禁言 踢人 QQ 静音 学习权限 注意事项'],
  ['models', '服务商与模型', '/models', '', '模型管理 路线 速度测试 供应商'],
  ['models', '模型分工与顺序', '/organs', '', '器官 模型分配 绑定 顺序'],
  ['models', '密钥管理', '/keys', '', '凭据 令牌 API Key'],
  ['memory', '表达、黑话与学习来源', '/learning', '', '学习 开关 词典 表达方式'],
  ['memory', '长期记忆与检索', '/memory', '', '资料 记忆管理'],
  ['pictures', '图片记忆', '/memory/images', '', '图片搜索'],
  ['advanced', '提示词模板', '/prompts', '', 'Prompt 管理'],
  ['advanced', '插件管理', '/plugins', '', '插件设置 扩展'],
] as const
export type Editor = typeof editors[number]

const legacyNames: Record<string, string> = {
  'heartbeat.inbox_debounce_enabled': 'heartbeat.message_debounce_mode',
  'heartbeat.inbox_debounce_max_restarts': 'heartbeat.planner_steering_max_interrupts',
  'heartbeat.idle_priority_handoff_enabled': 'heartbeat.priority_handoff_enabled',
  'memory.heuristic_fact_max_results': 'memory.heuristic_max_results',
  'style_guard.block_upstream_policy_errors': 'style_guard.intercept_model_errors',
  'chinese_typo.recall_delay_seconds': 'chinese_typo.correction_delay_seconds',
  'heartbeat.open_loops_enabled': 'heartbeat.thoughts_enabled',
  'heartbeat.open_loops_max_active': 'heartbeat.thoughts_max_active',
  'heartbeat.open_loops_decay_hours': 'heartbeat.thoughts_decay_hours',
  'heartbeat.thought_todo_max_pending': 'heartbeat.memos_max_items',
}

export function settingKey(key: string) {
  return Object.hasOwn(legacyNames, key) ? legacyNames[key] : key
}

const aliases: Record<string, string> = {
  'qzone.post_enabled': '发说说 发布说说 发动态 发状态 发表状态 发空间 空间发布 发朋友圈',
  'qq.poke_response_enabled': '戳一戳 戳人 拍一拍 被戳 戳我',
  'qq.friend_request_mode': '加好友 好友验证 自动通过 好友请求',
  'qq.group_invitation_mode': '邀请入群 群邀请 加群 群聊邀请',
  'qq.chat_actions_enabled': '主动戳人 QQ 动作',
  'heartbeat.qq_reaction_enabled': '表情回应 贴表情 表情反应 贴标签 表情回复',
  'heartbeat.qq_emoji_followup_cooldown_seconds': '表情频率 表情包频率 表情包发送频率 发图间隔 少发表情',
  'heartbeat.qq_emoji_duel_cooldown_seconds': '斗图频率 表情包发送频率 发图间隔',
  'heartbeat.typing_speed_multiplier': '回复快慢 回复速度 打字速度 回复太慢 回得慢',
  'heartbeat.thoughts_enabled': '正在惦记的事 未完之事 自主未完之事 念头',
  'heartbeat.memos_enabled': '待办事项 联想待办 备忘录',
  'heartbeat.memos_max_items': '待办上限 联想待办上限 备忘录上限',
  'chinese_typo.correction_delay_seconds': '撤回延迟 撤回延迟秒数 纠错等待 纠错延迟秒数',
  'heartbeat.message_debounce_mode': '等待连发 等待连续来信 防抖 快速回复 inbox_debounce_enabled',
  'initiative.enabled': '主动找我 主动说话 主动联系 主动聊天',
  'time.timezone': '时区 城市 当地时间 亚洲 北京时间 换日',
}
for (const [legacy, key] of Object.entries(legacyNames)) aliases[key] = [legacy, aliases[key]].join(' ')

export type Match = { key: string; tab: string; title: string; path: string[]; editor?: Editor }

export function searchDestinations(fields: ConfigField[], search: string, full: boolean): Match[] {
  const terms = search.toLowerCase().split(/\s+/).filter(Boolean)
  if (!terms.length) return []
  const rows: Match[] = []
  const add = (match: Match, extra: string) => {
    const text = [match.key, match.title, ...match.path, extra].join(' ').toLowerCase()
    if (terms.every(term => text.includes(term))) rows.push(match)
  }
  if (full) {
    add({ key: fontField.key, tab: 'basics', title: fontField.title, path: ['基础设置', '外观'] }, fontField.hint)
    for (const editor of editors) add({ key: editor[3] || editor[2], tab: editor[0], title: editor[1], editor, path: ['独立页面'] }, editor[4])
  }
  for (const field of fields) {
    const { destination, group, advanced } = scenarioFor(field)
    const section = configSections.find(([key]) => key === field.tab)
    const path = [destinations.find(([key]) => key === destination)![1], group]
    if (advanced) path.push(field.readonly ? '只读' : '高级')
    add({ key: field.key, tab: field.tab, title: field.title, path },
      [field.hint, settingHints[field.key], section?.[1], field.tab, aliases[field.key]].join(' '))
  }
  const rank = (match: Match) => match.key === search.trim() ? 0 : match.title === search.trim() ? 1
    : aliases[match.key]?.split(' ').includes(search.trim()) ? 2 : match.title.includes(search.trim()) ? 3 : 4
  return rows.sort((a, b) => rank(a) - rank(b))
}
