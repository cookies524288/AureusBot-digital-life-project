export type SpeechLine = { text: string; enabled?: boolean }
export type Rule = { name: string; pattern: string; replacement: string; enabled?: boolean }
export type Group = { name: string; casual?: boolean; rules?: SpeechLine[] }
export type Binding = { scope: string; group: string }
export type SettingsRow = string | Group | Rule | Binding

export const structuredLabels: Record<string, string> = {
  'style_guard.rules': '替换规则',
  'style_guard.policy_error_patterns': '报错匹配式',
  'speech_rules.groups': '发言组',
  'speech_rules.bindings': '会话绑定',
  'chinese_typo.blacklist': '受保护字词',
  'qzone.allowed_friend_account_ids': '好友账号',
}

export function newSettingsRow(key: string): SettingsRow {
  switch (key) {
    case 'style_guard.rules': return { name: '', pattern: '', replacement: '', enabled: true }
    case 'speech_rules.groups': return { name: '', casual: true, rules: [] }
    case 'speech_rules.bindings': return { scope: '', group: '' }
    default: return ''
  }
}

// Keep incomplete or duplicate keys in the draft until they can form a real mapping.
const bindingsPrefix = 'bindings:'
export function encodeRows(key: string, rows: SettingsRow[]) {
  return (key === 'speech_rules.bindings' ? bindingsPrefix : '') + JSON.stringify(rows)
}

export function decodeRows(key: string, raw: string): SettingsRow[] {
  if (key !== 'speech_rules.bindings') return JSON.parse(raw)
  if (raw.startsWith(bindingsPrefix)) return JSON.parse(raw.slice(bindingsPrefix.length))
  return Object.entries(JSON.parse(raw) as Record<string, string>).map(([scope, group]) => ({ scope, group }))
}

export function rowIssue(key: string, rows: SettingsRow[], index: number) {
  const row = rows[index]
  if (typeof row === 'string') {
    if (key === 'qzone.allowed_friend_account_ids') {
      if (!/^[1-9][0-9]{0,19}$/.test(row)) return '请填写 1–20 位账号，首位不能为零。'
      if (rows.indexOf(row) < index) return '这个账号已在列表中。'
    }
    if (!row.trim()) return '请填写内容或移除此行。'
    return
  }
  if ('scope' in row) {
    if (!row.scope || !row.group) return '请选择会话和发言组。'
    if (rows.slice(0, index).some(other => typeof other !== 'string' && 'scope' in other && other.scope === row.scope)) return '同一会话只能绑定一组。'
    return
  }
  if (!row.name?.trim() || [...row.name].length > 80) return '请填写 1–80 字的名称。'
  if ('pattern' in row) {
    if (!row.pattern || [...row.pattern].length > 500 || [...row.replacement].length > 500) return '匹配式不能为空，匹配式和替换内容各不超过 500 字。'
    return
  }
  if (rows.slice(0, index).some(other => typeof other !== 'string' && 'name' in other && other.name === row.name)) return '发言组不能重名。'
  if (row.rules?.some(rule => !rule.text?.trim() || [...rule.text].length > 400)) return '每条发言规则须为 1–400 字。'
}

export function parseRows(key: string, raw: string) {
  try {
    if (key === 'speech_rules.bindings' && raw.startsWith('[')) return { error: '请填写会话绑定。' }
    const rows = decodeRows(key, raw)
    if (!Array.isArray(rows)) return { error: '请填写列表。' }
    for (let index = 0; index < rows.length; index++) {
      const error = rowIssue(key, rows, index)
      if (error) return { error: `第 ${index + 1} 项：${error}` }
    }
    return { value: key === 'speech_rules.bindings'
      ? Object.fromEntries((rows as Binding[]).map(row => [row.scope, row.group])) : rows }
  } catch {
    return { error: '列表格式有误，请核对后重试。' }
  }
}
