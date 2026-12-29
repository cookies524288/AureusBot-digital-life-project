import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'

import { IconButton, ConfirmDialog, Field, Inline, Input, Select, Stack, Switch, Text, Textarea } from '../../ui'
import { FieldGroup, OptionRow } from '../../ui/Editing'
import { catalogOptions } from '../inbox/inbox-data'
import { decodeRows, encodeRows, newSettingsRow, rowIssue, structuredLabels, type Group, type SettingsRow } from './structured-values'

function RowActions<T>({ rows, index, change, blockLast }: {
  rows: T[]; index: number; change: (next: T[]) => void; blockLast?: boolean
}) {
  function move(to: number) {
    const next = [...rows]
    next.splice(to, 0, ...next.splice(index, 1))
    change(next)
  }
  return <Inline justify="end" gap="xs">
    <IconButton icon="arrowUp" label="上移" type="button" size="sm" disabled={!index} onClick={() => move(index - 1)} />
    <IconButton icon="arrowDown" label="下移" type="button" size="sm" disabled={index === rows.length - 1} onClick={() => move(index + 1)} />
    <IconButton icon="trash" label="移除" type="button" size="sm" disabled={blockLast && rows.length === 1}
      onClick={() => change(rows.filter((_, i) => i !== index))} />
  </Inline>
}

function SpeechLines({ row, update }: { row: Group; update: (row: Group) => void }) {
  const rules = row.rules ?? []
  return <>
    <OptionRow label="闲聊组"><Switch checked={row.casual ?? true} onChange={e => update({ ...row, casual: e.target.checked })} /></OptionRow>
    {rules.map((rule, index) => {
      const change = (value: typeof rule) => update({ ...row, rules: rules.map((item, i) => i === index ? value : item) })
      return <Stack key={index} gap="xs">
        <Field label={'发言规则 ' + (index + 1)}><Textarea value={rule.text} onChange={e => change({ ...rule, text: e.target.value })} /></Field>
        <OptionRow label="启用本条"><Switch checked={rule.enabled ?? true} onChange={e => change({ ...rule, enabled: e.target.checked })} /></OptionRow>
        <RowActions rows={rules} index={index} change={next => update({ ...row, rules: next })} />
      </Stack>
    })}
    <Inline justify="end"><IconButton icon="plus" label="添加组内规则" type="button" disabled={rules.length >= 20}
      onClick={() => update({ ...row, rules: [...rules, { text: '', enabled: true }] })} /></Inline>
  </>
}

export function GroupSelect({ groups, value, onChange, id, disabled }: {
  groups: Group[]; value: string; onChange: (value: string) => void; id?: string; disabled?: boolean
}) {
  const names = new Set(groups.map(group => group.name).filter(Boolean))
  if (value) names.add(value)
  return <Select id={id} disabled={disabled} value={value} aria-label={id ? '全局规则组' : '绑定发言组'} onChange={e => onChange(e.target.value)}
    options={[{ value: '', label: id ? '不使用全局组' : '请选择发言组' },
      ...[...names].map(name => ({ value: name, label: name }))]} />
}

export function StructuredEditor({ id, name, raw, onChange, disabled, groups }: {
  id?: string; name: string; raw: string; onChange: (value: string) => void; disabled: boolean; groups: Group[]
}) {
  const [confirm, setConfirm] = useState(false)
  const friends = name === 'qzone.allowed_friend_account_ids'
  const binding = name === 'speech_rules.bindings'
  const catalog = useQuery({ ...catalogOptions, enabled: binding && !disabled })
  const choices = new Map([['qzone', 'QQ 空间']])
  for (const { key, name } of catalog.data?.conversations ?? []) {
    const scope = JSON.stringify([key.platform, key.account_id, key.kind, key.recipient_id, key.temporary_group_id ?? ''])
    choices.set(scope, `${name}（${key.account_id} / ${key.recipient_id}）`)
  }
  const rows = decodeRows(name, raw)
  const change = (next: SettingsRow[]) => onChange(encodeRows(name, next))
  return <FieldGroup id={id} disabled={disabled} label={structuredLabels[name] + '（' + rows.length + ' 项）'}>
    {friends && <Stack gap="xs">
      <Select aria-label="可互动的好友范围" value={rows.length ? 'listed' : 'all'}
        onChange={event => event.target.value === 'all' ? setConfirm(true) : change([''])}
        options={[{ value: 'all', label: '所有好友' }, { value: 'listed', label: '仅列表内好友' }]} />
      {confirm && <ConfirmDialog open title="允许所有好友？" message="将清空好友限制。其他互动权限仍然生效。"
        onCancel={() => setConfirm(false)} onConfirm={() => { setConfirm(false); change([]) }} />}
    </Stack>}
    {binding && catalog.isError && <Text role="alert">无法读取会话，保留原绑定。<IconButton icon="refresh" label="重试" type="button"
      onClick={() => void catalog.refetch()} /></Text>}
    {rows.map((row, index) => {
      const update = (next: SettingsRow) => change(rows.map((item, i) => i === index ? next : item))
      const issue = rowIssue(name, rows, index)
      return <Stack key={index} gap="xs" role="group" aria-label={`第 ${index + 1} 项`}>
        {typeof row === 'string'
          ? <Input aria-label={`${structuredLabels[name]} ${index + 1}`} value={row} onChange={e => update(e.target.value)} />
          : 'scope' in row ? <>
            <Select aria-label="选择会话" value={row.scope} onChange={e => update({ ...row, scope: e.target.value })}
              options={[
                { value: '', label: '请选择会话' },
                ...(row.scope && !choices.has(row.scope) ? [{ value: row.scope, label: '原有绑定 ' + row.scope }] : []),
                ...[...choices].map(([value, label]) => ({ value, label })),
              ]} />
            <GroupSelect groups={groups} value={row.group} onChange={group => update({ ...row, group })} />
          </> : <>
            <Field label="名称"><Input value={row.name} onChange={e => update({ ...row, name: e.target.value })} /></Field>
            {'pattern' in row ? <>
              <Field label="匹配式"><Input value={row.pattern} onChange={e => update({ ...row, pattern: e.target.value })} /></Field>
              <Field label="替换为"><Input value={row.replacement} onChange={e => update({ ...row, replacement: e.target.value })} /></Field>
              <OptionRow label="启用"><Switch checked={row.enabled ?? true} onChange={e => update({ ...row, enabled: e.target.checked })} /></OptionRow>
            </> : <SpeechLines row={row} update={update} />}
          </>}
        {issue && <Text role="alert">{issue}</Text>}
        <RowActions rows={rows} index={index} change={change} blockLast={friends} />
      </Stack>
    })}
    <Inline justify="end"><IconButton icon="plus" label={`添加${structuredLabels[name]}`} type="button" onClick={() => change([...rows, newSettingsRow(name)])} /></Inline>
  </FieldGroup>
}
