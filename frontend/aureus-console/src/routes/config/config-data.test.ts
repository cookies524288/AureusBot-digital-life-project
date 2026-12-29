import { expect, test } from 'vitest'

import { configDisplayValue, configReceipt, configFieldEffect, configFields, configGroups, visibleConfigTabs, nestedChanges, parseConfigValue, searchConfig, type ConfigData } from './config-data'

test('心跳设置从元数据读取子代理开关和器官名', () => {
  const dispatchHint = '给 Planner 提供 subagent 工具：把自包含的查询或整理任务交给子代理，子代理在独立上下文里多轮调用被授权的工具，只把结论交还给 Planner。'
  const organHint = '可选：指定子代理执行多轮工具调用时使用的器官名；留空时默认复用 planner 器官。保存后重启生效。'
  const data: ConfigData = {
    biochemical_sources: {}, chat_meme_glossary_count: 0,
    exists: true, readonly: [], password_sections: [], no_default: [],
    config: { heartbeat: { planner_subagent_enabled: true, planner_subagent_organ: '' } },
    schema: { properties: { heartbeat: { properties: {
      planner_subagent_enabled: { type: 'boolean', default: true,
        'x-aureus-meta': { title: '子代理任务派发', hint: dispatchHint, tab: 'heartbeat', order: 64 } },
      planner_subagent_organ: { type: 'string', default: '',
        'x-aureus-meta': { title: '子代理使用器官', hint: organHint, tab: 'heartbeat', order: 65 } },
    } } } },
  }
  const fields = configFields(data, true)
  expect(fields).toMatchObject([
    { key: 'heartbeat.planner_subagent_enabled', title: '子代理任务派发', hint: dispatchHint,
      tab: 'heartbeat', original: true, effect: 'restart', schema: { type: 'boolean' } },
    { key: 'heartbeat.planner_subagent_organ', title: '子代理使用器官', hint: organHint,
      tab: 'heartbeat', original: '', effect: 'restart', schema: { type: 'string' } },
  ])
})

test('补图阈值保留物理键并迁入通用表情分区', () => {
  const data: ConfigData = {
    biochemical_sources: {}, chat_meme_glossary_count: 0,
    exists: true, readonly: ['config_version'], password_sections: [], no_default: [],
    config: { config_version: 1, log_level: 'INFO', heartbeat: { qq_emoji_followup_threshold: 0.25 } },
    schema: { properties: {
      config_version: { type: 'integer', const: 1, 'x-aureus-meta': { title: '配置版本', hint: '配置版本。', tab: '' } },
      log_level: { type: 'string', enum: ['INFO', 'DEBUG'], default: 'INFO',
        'x-aureus-meta': { title: '日志级别', hint: '日志设置。', tab: '', effect: 'live', choice_labels: { INFO: '普通', DEBUG: '调试' }, order: 1 } },
      heartbeat: { $ref: '#/$defs/Heartbeat' },
    }, $defs: { Heartbeat: { properties: {
      qq_emoji_followup_threshold: { type: 'number', minimum: 0, maximum: 1, default: 0.42,
        'x-aureus-meta': { title: '补图匹配阈值', hint: '每张候选的内容相关度至少为 0.35。', tab: 'emoji', group: 'emoji' } },
    } } } },
  }
  const fields = configFields(data, true)
  const threshold = fields.find(item => item.key === 'heartbeat.qq_emoji_followup_threshold')!
  expect(fields.find(item => item.key === 'config_version')).toMatchObject({ readonly: true, canRestore: false })
  expect(searchConfig(fields, '补图 匹配阈值', true)).toEqual([
    { key: threshold.key, tab: 'emoji', title: '补图匹配阈值 · 表情与斗图 · emoji', path: ['表情与斗图', 'emoji'] },
  ])
  expect(searchConfig(fields, 'log_level', true)).toEqual([{ key: 'log_level', tab: '', title: '日志级别 · 通用', path: ['通用'] }])
  expect(fields[0]).toMatchObject({ key: 'log_level', effect: 'live', choiceLabels: { DEBUG: '调试' } })
  expect(threshold).toMatchObject({ original: 0.25, defaultValue: 0.42, tab: 'emoji', canRestore: true, effect: 'restart' })
  expect(parseConfigValue(threshold, '0.7')).toEqual({ value: 0.7 })
  expect(parseConfigValue(threshold, '1.1').error).toBeTruthy()
  expect(nestedChanges({ log_level: 'DEBUG', [threshold.key]: 0.7 }))
    .toEqual({ log_level: 'DEBUG', heartbeat: { qq_emoji_followup_threshold: 0.7 } })
})

test('QQ 补图与斗图冷却分别显示有效值，并按真实配置键保存', () => {
  const cooldown = { type: 'number', minimum: 0, maximum: 86400 }
  const data: ConfigData = {
    biochemical_sources: {}, chat_meme_glossary_count: 0,
    exists: true, readonly: [], password_sections: [], no_default: [],
    config: { heartbeat: { qq_emoji_followup_cooldown_seconds: 75, qq_emoji_duel_cooldown_seconds: 75 } },
    schema: { properties: { heartbeat: { $ref: '#/$defs/HeartbeatConfig' } }, $defs: { HeartbeatConfig: { properties: {
      qq_emoji_followup_cooldown_seconds: { ...cooldown, default: 60,
        'x-aureus-meta': { title: '正文补图冷却（秒）', hint: '', tab: 'emoji', group: 'emoji' } },
      qq_emoji_duel_cooldown_seconds: { ...cooldown, default: 180,
        'x-aureus-meta': { title: '自动斗图冷却（秒）', hint: '', tab: 'emoji', group: 'emoji' } },
    } } } },
  }
  for (const full of [true]) {
    const fields = configFields(data, full)
    const followup = fields.find(field => field.key === 'heartbeat.qq_emoji_followup_cooldown_seconds')!
    const duel = fields.find(field => field.key === 'heartbeat.qq_emoji_duel_cooldown_seconds')!
    expect(followup).toMatchObject({ title: '正文补图冷却（秒）', original: 75, defaultValue: 60, tab: 'emoji', readonly: false, canRestore: true })
    expect(duel).toMatchObject({ title: '自动斗图冷却（秒）', original: 75, defaultValue: 180, tab: 'emoji', readonly: false, canRestore: true })
    expect(parseConfigValue(duel, '86401').error).toBeTruthy()
    expect(nestedChanges({ [followup.key]: parseConfigValue(followup, '0').value }))
      .toEqual({ heartbeat: { qq_emoji_followup_cooldown_seconds: 0 } })
    expect(nestedChanges({ [duel.key]: parseConfigValue(duel, '210.5').value }))
      .toEqual({ heartbeat: { qq_emoji_duel_cooldown_seconds: 210.5 } })
  }
})

test('QQ 空间工作目录支持填写和清空', () => {
  const data: ConfigData = {
    biochemical_sources: {}, chat_meme_glossary_count: 0,
    exists: true, readonly: [], password_sections: [], no_default: [],
    config: { qzone: { bot_work_directory: 'E:/Aureus' } },
    schema: { properties: { qzone: { $ref: '#/$defs/QzoneConfig' } }, $defs: { QzoneConfig: { properties: {
      bot_work_directory: { type: 'string', default: '',
        'x-aureus-meta': { title: 'Bot 个人工作目录', hint: 'Gallery 子目录', tab: 'qq', group: 'qzone' } },
    } } } },
  }
  const [field] = configFields(data, true, true)
  expect(field).toMatchObject({ key: 'qzone.bot_work_directory', tab: 'qq', group: 'qzone', title: 'Bot 个人工作目录', defaultValue: '' })
  expect(searchConfig([field], 'Gallery', true)).toHaveLength(1)
  for (const path of ['E:/合成图库', '']) {
    expect(nestedChanges({ [field.key]: parseConfigValue(field, path).value })).toEqual({ qzone: { bot_work_directory: path } })
  }
})


test('元数据新增分组无需登记前端映射，并遵守隐藏与只读理由', () => {
  const data: ConfigData = {
    biochemical_sources: {}, chat_meme_glossary_count: 0,
    exists: false, readonly: [], no_default: [], password_sections: [], config: {},
    schema: { properties: {
      preview: { type: 'boolean', default: false, 'x-aureus-meta': {
        title: '预览开关', hint: '将预览设为可见。', tab: '新区域', group: '可见性', effect: 'live',
      } },
      managed: { anyOf: [{ type: 'string' }, { type: 'null' }], default: null, 'x-aureus-meta': {
        title: '实例标签', hint: '由实例管理员配置。', tab: '新区域', group: '可见性', readonly_reason: '请在实例启动前配置。',
      } },
      hidden: { type: 'boolean', 'x-aureus-meta': { title: '隐藏选项', hint: '', tab: '新区域', hidden: true } },
      internal: { type: 'string' },
    } },
  }
  const fields = configFields(data, true)
  expect(fields.map(field => field.key)).toEqual(['preview', 'managed'])
  expect(configFields(data)).toHaveLength(2)
  expect(visibleConfigTabs(fields).some(([key]) => key === '新区域')).toBe(true)
  expect(configGroups(fields, '新区域').map(group => [group.title, group.fields.length])).toEqual([['可见性', 2]])
  expect(configFieldEffect(fields[0])).toBe('立即生效')
  expect(fields[1]).toMatchObject({ readonly: true, canRestore: false, readonlyReason: '请在实例启动前配置。', schema: { type: 'string' } })
})

test('规则组与会话绑定能一起提交、清空并恢复工厂默认值', () => {
  const data: ConfigData = {
    biochemical_sources: {}, chat_meme_glossary_count: 0,
    exists: true, readonly: [], password_sections: [], no_default: [],
    config: { speech_rules: { groups: [], bindings: {} } },
    schema: { properties: { speech_rules: { $ref: '#/$defs/SpeechRulesConfig' } },
      $defs: { SpeechRulesConfig: { properties: {
        groups: { type: 'array', default: [],
          'x-aureus-meta': { title: '发言规则组', hint: '', tab: 'speech_rules' } },
        bindings: { type: 'object', default: {},
          'x-aureus-meta': { title: '会话绑定', hint: '', tab: 'speech_rules' } },
      } } } },
  }
  const [groups, bindings] = configFields(data)
  expect(bindings).toMatchObject({ key: 'speech_rules.bindings', defaultValue: {}, canRestore: true })
  for (const rules of [
    { groups: [{ name: '甲', rules: [{ text: '简短' }] }], bindings: { 'qq.group:123': '甲' } },
    { groups: [], bindings: {} },
  ]) {
    expect(nestedChanges({
      [groups.key]: parseConfigValue(groups, JSON.stringify(rules.groups)).value,
      [bindings.key]: parseConfigValue(bindings, JSON.stringify(rules.bindings)).value,
    })).toEqual({ speech_rules: rules })
  }
  expect(parseConfigValue(bindings, '[]').error).toBeTruthy()
  expect(parseConfigValue(groups, '{}').error).toBeTruthy()
})

test('空字符串与移除可选覆盖分别提交，必填值不能清空', () => {
  const meta = { title: '合成字段', hint: '', tab: 'heartbeat' }
  const data: ConfigData = {
    biochemical_sources: {}, chat_meme_glossary_count: 0,
    exists: true, readonly: [], password_sections: ['safety'], no_default: ['exploration.search_endpoint'],
    config: { heartbeat: { planner_subagent_organ: 'vlm', inbox_read_limit: 12 },
      exploration: { search_endpoint: 'https://example.test' }, time: { timezone: 'UTC' },
      safety: { monthly_token_limit: 10 } },
    schema: { properties: {
      heartbeat: { properties: {
        planner_subagent_organ: { type: 'string', default: '', 'x-aureus-meta': meta },
        inbox_read_limit: { type: 'integer', default: 15, 'x-aureus-meta': meta },
      } },
      exploration: { properties: { search_endpoint: { type: 'string', default: '', 'x-aureus-meta': meta } } },
      time: { properties: { timezone: { anyOf: [{ type: 'string' }, { type: 'null' }], default: null, 'x-aureus-meta': meta } } },
      safety: { properties: { monthly_token_limit: { anyOf: [{ type: 'integer' }, { type: 'null' }], default: null, 'x-aureus-meta': meta } } },
    } },
  }
  const fields = configFields(data)
  const changed = Object.fromEntries(fields.filter(field => field.key !== 'heartbeat.inbox_read_limit')
    .map(field => [field.key, parseConfigValue(field, '').value]))
  expect(nestedChanges(changed)).toEqual({ heartbeat: { planner_subagent_organ: '' },
    exploration: { search_endpoint: '' }, time: { timezone: null }, safety: { monthly_token_limit: null } })
  expect(fields.find(field => field.key === 'exploration.search_endpoint')?.canRestore).toBe(false)
  expect(parseConfigValue(fields.find(field => field.key === 'heartbeat.inbox_read_limit')!, '').error).toBeTruthy()
  expect(configDisplayValue(fields[0], '')).toBe('空白')
  expect(configDisplayValue(fields[0], null)).toBe('未指定')
})

test('当前操作的反馈区分无改动、与运行值一致及等待重启', () => {
  expect(configReceipt('已保存', false, false)).toBe('设置没有变化。')
  expect(configReceipt('已保存', true, false)).toBe('已保存，与当前运行值一致。')
  expect(configReceipt('已恢复默认', true, true)).toBe('已恢复默认，重启后生效。')
})

test('纠错延迟校验支持数字和范围，拒绝非法格式、倒挂和越界', () => {
  const data: ConfigData = {
    biochemical_sources: {}, chat_meme_glossary_count: 0,
    exists: true, readonly: [], password_sections: [], no_default: [],
    config: { chinese_typo: { correction_delay_seconds: '1.5-3' } },
    schema: { properties: { chinese_typo: { properties: {
      correction_delay_seconds: { type: 'string', default: '1.5-3',
        'x-aureus-meta': { title: '纠错延迟', hint: '', tab: 'chinese_typo', order: 35 } },
    } } } },
  }
  const [field] = configFields(data)
  expect(parseConfigValue(field, '1.5-3')).toEqual({ value: '1.5-3' })
  expect(parseConfigValue(field, ' 1.5 - 3 ')).toEqual({ value: '1.5-3' })
  expect(parseConfigValue(field, '2')).toEqual({ value: '2' })
  expect(parseConfigValue(field, '0')).toEqual({ value: '0' })
  expect(parseConfigValue(field, '0-30')).toEqual({ value: '0-30' })
  for (const invalid of ['', 'abc', '1.5-', '-1', '1-2-3', '1.5~3', '3-1.5', '30.1', '1-31']) {
    expect(parseConfigValue(field, invalid).error).toBeTruthy()
  }
})
