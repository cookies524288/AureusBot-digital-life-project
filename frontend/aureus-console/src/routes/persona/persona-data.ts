import { api, apiData, apiFailure, ApiError, jsonPost } from '../../lib/api'

const settingsPath = '/api/settings'
export const personaKey = ['persona', 'settings'] as const
export const personaDraftKey = ['persona', 'draft'] as const
export const personaWriteKey = ['persona', 'write'] as const

export const growthLayers = {
  mutable: '可变人格', behavior_style: '行为风格', expression_style: '表达风格',
} as const
export type GrowthLayer = keyof typeof growthLayers
export const growthKeys = Object.keys(growthLayers) as GrowthLayer[]
export const genders = ['男', '女', '其它'] as const
type Gender = typeof genders[number]
type Locks = Record<GrowthLayer, boolean>
export interface Account { platform: string; id: string }
export interface PersonaVersion { id: number; source: string; time: string; content: string }
export interface OwnerGrant extends Account { source: 'internal' | 'profile' | 'verified' | 'legacy' }
export interface PersonaSettings {
  owner_grants?: OwnerGrant[]
  layers: Record<GrowthLayer | 'immutable', string> & {
    facts: {
      facts: { name: string; alias_names: string[]; gender: string; birthday: string }
      user: { name: string; accounts: Account[] }
    }
  }
  locks: Locks
  history: Record<GrowthLayer, PersonaVersion[]>
  bot_pronoun: string
}

export interface BaselineFields {
  name: string; aliases: string; gender: Gender | ''; birthday: string; userName: string; accounts: string; immutable: string
}

export type EditTarget = { section: 'text'; layer: GrowthLayer } | { section: 'locks'; layer?: GrowthLayer } | { section: 'baseline' }
export interface Drafts {
  text?: Partial<Record<GrowthLayer, string>>
  locks?: Partial<Locks>
  restoreLocks?: GrowthLayer[]
  lockUndo?: { layer: GrowthLayer; before: boolean }
  baseline?: Partial<BaselineFields>
  accountBase?: Account[]
  receipt?: { target: EditTarget; message: string }
}

export function baselineFields(settings: PersonaSettings): BaselineFields {
  const { facts, user } = settings.layers.facts
  return {
    name: facts.name, aliases: facts.alias_names.join('，'),
    gender: genders.find(option => option === facts.gender) ?? '', birthday: facts.birthday,
    userName: user.name, accounts: user.accounts.map(account => `${account.platform}:${account.id}`).join('\n'),
    immutable: settings.layers.immutable,
  }
}

export function revokeOwner(user: PersonaSettings['layers']['facts']['user'], { platform, id }: Account, password: string) {
  if (!password) throw new Error('撤销授权需要输入下方的当前密码。')
  const accounts = user.accounts.filter(account => account.platform !== platform || account.id !== id)
  return { user: { name: user.name, accounts }, password, expected_accounts: user.accounts, revoke_accounts: [{ platform, id }] }
}

export function baselineWrite(fields: BaselineFields, original: BaselineFields, password: string) {
  const accounts = fields.accounts.split('\n').map(line => line.trim()).filter(Boolean).map(line => {
    const split = line.indexOf(':')
    const platform = line.slice(0, split).trim()
    const id = line.slice(split + 1).trim()
    if (split < 1 || !platform || !id) throw new Error('账号要写成 平台:账号，比如 qq:10000。')
    return { platform, id }
  })
  if (!password) throw new Error('修改设定需要输入当前密码。')
  return {
    password, text: { immutable: fields.immutable },
    facts: { name: fields.name.trim(), alias_names: fields.aliases.split(/[,，]/).map(alias => alias.trim()).filter(Boolean),
      birthday: fields.birthday.trim(), ...(fields.gender && fields.gender !== original.gender ? { gender: fields.gender } : {}) },
    user: { name: fields.userName.trim(), accounts },
  }
}

export function editField<Fields extends object, Key extends keyof Fields>(draft: Partial<Fields> | undefined, key: Key, value: Fields[Key], base: Fields) {
  const next: Partial<Fields> = { ...draft }
  if (value === base[key]) delete next[key]
  else next[key] = value
  return next
}

export function editBaseline(drafts: Drafts, key: keyof BaselineFields, value: string, original: BaselineFields, accounts: Account[]) {
  const baseline = editField(drafts.baseline, key, value, original)
  return { ...drafts, baseline, accountBase: baseline.accounts === undefined ? undefined : drafts.accountBase ?? accounts }
}

export function finishReceipt(drafts: Drafts): Drafts {
  const { receipt, ...next } = drafts
  if (!receipt) return drafts
  const target = receipt.target
  if (target.section === 'baseline') {
    delete next.baseline
    delete next.accountBase
  }
  else if (target.section === 'locks' && !target.layer) delete next.locks
  else if (target.section === 'locks' && target.layer) {
    next.locks = { ...next.locks }
    delete next.locks[target.layer]
    next.restoreLocks = next.restoreLocks?.filter(layer => layer !== target.layer)
  } else if (target.section === 'text') {
    next.text = { ...next.text }
    delete next.text[target.layer]
  }
  return next
}

export function readPersona(signal: AbortSignal) {
  return apiData<PersonaSettings>(settingsPath, { signal })
}

export async function writePersona(path: '' | '/rollback' | '/locks/restore-default', body: object) {
  const options = jsonPost(body)
  const result = await api<{ changed?: string[]; value?: boolean }>(settingsPath + path, {
    ...options, method: path ? 'POST' : 'PUT',
  })
  if (!result.ok) {
    const failure = apiFailure(result)
    const detail = result.data && 'detail' in result.data ? result.data.detail : null
    const messages = Array.isArray(detail) ? detail.flatMap((entry: { msg?: unknown } | null) =>
      typeof entry?.msg === 'string' ? [entry.msg] : []) : []
    throw messages.length ? new ApiError(failure.status, messages.join('；')) : failure
  }
  if (path === '/locks/restore-default' ? typeof result.data?.value !== 'boolean' : !Array.isArray(result.data?.changed)) {
    throw new ApiError(result.status, '服务未返回预期的保存回执。')
  }
}
