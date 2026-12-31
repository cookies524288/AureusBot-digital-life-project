import type { QueryClient } from '@tanstack/react-query'
import { ApiError } from '../../lib/api'
import { getAuth } from '../../lib/auth'
import { queryKeys } from '../../lib/query'
import { typedPut } from '../../lib/typed-api'
import { modelsKey } from '../models/models-data'
import type { MemoCapacity } from './memo-capacity'
import {
  changeConfigValue, configDependencyReason, configError, configKey, configOptions, configReceipt, configSection,
  memoLimitKey, nestedChanges, parseConfigValue, retentionReduction, type ConfigData, type ConfigField,
} from './config-data'

export const draftRoot = ['config', 'draft'] as const
export const globalDraft = [...draftRoot, 'global'] as const
export const qqDraft = [...draftRoot, 'qq'] as const
type DraftKey = typeof globalDraft | typeof qqDraft
export type Entry = [ConfigField, string | boolean]
type Values = Record<string, unknown>
type Undo = { previous: Values; saved: Values }
export interface Draft {
  raw: Record<string, string | boolean>
  values: Values
  errors: Record<string, string>
  expected: Values
  pending?: string[]
  reviewKeys?: string[]
  failed?: string
  receipt?: string
  undo?: Undo
}

export const emptyDraft = (): Draft => ({ raw: {}, values: {}, errors: {}, expected: {} })
const same = (left: unknown, right: unknown) => JSON.stringify(left) === JSON.stringify(right)
export const EDIT_DELAY = 500
const timers = new WeakMap<QueryClient, Map<DraftKey, ReturnType<typeof setTimeout>>>()

export function removeFields(draft: Draft, keys: string[]) {
  const next = { ...draft, raw: { ...draft.raw }, values: { ...draft.values },
    errors: { ...draft.errors }, expected: { ...draft.expected } }
  for (const key of keys) {
    delete next.raw[key]
    delete next.values[key]
    delete next.errors[key]
    delete next.expected[key]
    next.reviewKeys = next.reviewKeys?.filter(other => other !== key)
  }
  return next
}

export function editDraft(draft: Draft, entries: Entry[]) {
  const next = removeFields(draft, entries.map(([field]) => field.key))
  next.receipt = undefined
  for (const [field, raw] of entries) {
    const key = field.key
    const parsed = parseConfigValue(field, raw)
    if (!draft.pending?.includes(key) && !parsed.error && same(parsed.value, field.original)) continue
    next.raw[key] = raw
    next.expected[key] = draft.expected && key in draft.expected ? draft.expected[key] : field.original
    if (parsed.error) next.errors[key] = parsed.error
    else next.values[key] = parsed.value
  }
  if (!Object.keys(next.raw).length || !Object.keys(draft.raw).length) next.failed = undefined
  return next
}

export function requiresReview(field: ConfigField, value: unknown, data: ConfigData) {
  if (data.password_sections.includes(field.section)) return true
  if (retentionReduction(field, value, data)) return true
  if (field.key === 'qzone.allowed_friend_account_ids' || field.key === 'heartbeat.qq_reaction_allowed_ids'
    || field.key === 'qzone.bot_work_directory' || field.key === 'exploration.search_endpoint') return true
  return value === true && (/^(qq\.|qzone\.|heartbeat\.(chat_|qq_repeat|qq_reaction_enabled|qq_emoji_(collection|review_auto_register)))/.test(field.key)
    || /^initiative\.(enabled|allow_|share_)/.test(field.key)
    || ['exploration.enabled', 'persona_growth.enabled', 'people.profile_alias_maintenance_in_reply_enabled',
      'people.profile_content_maintenance_in_reply_enabled'].includes(field.key))
}

export function automaticKeys(fields: ConfigField[], draft: Draft, data: ConfigData) {
  return fields.filter(field => field.key in draft.values
    && !draft.reviewKeys?.includes(field.key) && !requiresReview(field, draft.values[field.key], data)
    && !configDependencyReason(field, data, draft.raw)).map(field => field.key)
}

export function acknowledge(draft: Draft, sent: Values, expected: Values, receipt: string) {
  const next = removeFields(draft, Object.keys(sent).filter(key => same(draft.values[key], sent[key])))
  for (const key of Object.keys(sent)) {
    if (key in next.raw) next.expected[key] = sent[key]
  }
  next.pending = undefined
  next.undo = { previous: expected, saved: sent }
  next.receipt = Object.keys(next.raw).length ? undefined : receipt
  next.failed = undefined
  return next
}

/** 写入已确认但还未重新读取时，保留本次未触及的差异。 */
export function savedConfig(data: ConfigData, config: ConfigData['config'], fields: ConfigField[],
  result: { changed: string[]; restart_required: boolean; memos_removed?: number }) {
  const pending = { ...data.pending_runtime }
  for (const { key, effect, section, field } of fields) {
    if (!result.changed.includes(key)) continue
    const running = Object.hasOwn(pending, key) ? pending[key] : configSection(data.config, section)[field]
    const applied = key === memoLimitKey ? result.memos_removed != null : effect === 'live'
    if (!result.restart_required || applied || same(configSection(config, section)[field], running)) delete pending[key]
    else pending[key] = running
  }
  return { ...data, config, pending_runtime: pending }
}

export function invalidateRelated(client: QueryClient, keys: string[]) {
  for (const queryKey of [queryKeys.overview, queryKeys.inbox, queryKeys.qqStatus, queryKeys.people, queryKeys.persona]) {
    void client.invalidateQueries({ queryKey })
  }
  if (keys.includes('heartbeat.planner_context_max_tokens')) void client.invalidateQueries({ queryKey: modelsKey })
  if (keys.includes(memoLimitKey)) void client.invalidateQueries({ queryKey: queryKeys.monitor })
}

export function refreshCapacity(client: QueryClient) {
  for (const queryKey of [configKey, queryKeys.overview, queryKeys.monitor]) {
    void client.invalidateQueries({ queryKey })
  }
}

// Query-owned drafts survive a route switch. Never send passwords through a timer or a cache.
export function runtimeEditor(client: QueryClient, draftKey: DraftKey, fields: ConfigField[]) {
  const session = getAuth()
  const current = () => getAuth() === session && session.mode === 'ready'
  const read = () => client.getQueryData<Draft>(draftKey)
  const write = (draft: Draft) => client.setQueryData(draftKey, draft)
  const options = { ...configOptions, staleTime: 0 }
  function pause() {
    const scheduled = timers.get(client)
    clearTimeout(scheduled?.get(draftKey))
    scheduled?.delete(draftKey)
  }
  function schedule(next: Draft, immediate: boolean, changed?: string[]) {
    pause()
    const scheduled = write(next)
    if (next.pending || next.failed) return
    const flush = () => {
      const data = client.getQueryData<ConfigData>(configKey)
      if (!current() || read() !== scheduled || !data) return
      const eligible = automaticKeys(fields, next, data)
      const keys = immediate && changed ? eligible.filter(key => changed.includes(key)) : eligible
      if (keys.length) void save(keys)
      else if (immediate && eligible.length) schedule(next, false)
    }
    if (immediate) flush()
    else {
      const scheduled = timers.get(client) ?? new Map<DraftKey, ReturnType<typeof setTimeout>>()
      timers.set(client, scheduled)
      scheduled.set(draftKey, setTimeout(() => {
        scheduled.delete(draftKey)
        flush()
      }, EDIT_DELAY))
    }
  }

  async function save(keys: string[], password?: string, confirmRetention = false,
    capacity?: Pick<MemoCapacity, 'saved_limit' | 'snapshot'>) {
    const draft = read()
    if (!current() || !draft || draft.pending || !keys.length) return
    pause()
    const sent = Object.fromEntries(keys.map(key => [key, draft.values[key]]))
    const expected = Object.fromEntries(keys.map(key => [key, draft.expected[key]]))
    // A fresh review shows the current saved limit. Other fields still bind to their original drafts.
    if (capacity && memoLimitKey in sent) expected[memoLimitKey] = capacity.saved_limit
    write({ ...draft, pending: keys, failed: undefined, receipt: undefined })
    try {
      const result = await typedPut('/api/config', { changes: nestedChanges(sent), expected, password,
        confirm_retention: confirmRetention, memo_capacity_snapshot: capacity?.snapshot })
      if (!current()) return
      await client.cancelQueries({ queryKey: configKey, exact: true })
      if (!current() || !read()) return
      // Apply the acknowledged baseline before the reread, even if that read later fails.
      client.setQueryData<ConfigData>(configKey, data => {
        if (!data) return data
        let config = data.config
        for (const field of fields.filter(field => field.key in sent)) {
          config = changeConfigValue(config, field, sent[field.key])
        }
        return savedConfig(data, config, fields, result)
      })
      const receipt = configReceipt('配置已保存（改了 ' + result.changed.length + ' 项）',
        !!result.changed.length, result.restart_required, result.memos_removed)
      const acknowledged = acknowledge(read()!, sent, expected, receipt)
      write({ ...acknowledged, pending: [] })
      invalidateRelated(client, keys)
      await client.fetchQuery(options)
      const latest = read()
      if (current() && latest) {
        const remaining = { ...latest, pending: undefined }
        if (Object.keys(latest.raw).length) schedule(remaining, false)
        else write(remaining)
      }
    } catch (failure) {
      const latest = read()
      if (!current() || !latest) return
      if (failure instanceof ApiError && failure.detail?.code === 'memo_cleanup_incomplete') {
        const saved = acknowledge(latest, sent, expected, '')
        write({ ...saved, failed: failure.message })
        invalidateRelated(client, keys)
        refreshCapacity(client)
        return
      }
      if (failure instanceof ApiError && failure.detail?.code === 'memo_capacity_review_required') {
        refreshCapacity(client)
      }
      const prefix = latest.pending?.length ? '未保存，草稿已保留。' : '已保存，但重新读取失败。'
      write({ ...latest, pending: undefined, failed: prefix + configError(failure) })
    }
  }
  return { read, write, save, schedule, pause }
}
