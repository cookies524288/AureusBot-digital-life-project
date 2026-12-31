import { Badge, IconButton, Card, CardHeading, Disclosure, Field, Grid, Inline, Input, ListRow, NavItem,
  RecordList, Select, Stack, Switch, Text, Textarea, Timestamp } from '../../ui'
import { EditForm, SettingRow } from '../../ui/Editing'
import { useEffect } from 'react'
import type { FormEvent } from 'react'

import { genders, growthKeys, growthLayers, type Account, type OwnerGrant, type BaselineFields, type GrowthLayer, type PersonaVersion } from './persona-data'

function versionSummary(content: string): string {
  const limit = 60
  const text = content.replace(/\s+/g, ' ').trim()
  const characters = Array.from(text)
  return characters.length > limit ? characters.slice(0, limit).join('') + '...' : text
}

function versionTime(value: string) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return `${date.getMonth() + 1}月${date.getDate()}日 ${String(date.getHours()).padStart(2, '0')}:${String(date.getMinutes()).padStart(2, '0')}`
}

export function LayerEditor({ layer, value, changed, history, onChange, onSave, onRollback }: {
  layer: GrowthLayer; value: string; changed: boolean; history: PersonaVersion[]
  onChange: (text: string) => void; onSave: () => void; onRollback: (version: PersonaVersion) => void
}) {
  const label = growthLayers[layer]
  return <Card role="region" aria-label={label}>
    <Stack>
      <CardHeading level={2} title={label} actions={
        <IconButton icon="save" label={`保存${label}`} variant="primary" disabled={!changed} onClick={onSave} />} />
      <Text id={`persona-${layer}-hint`}>用第一人称“我”填写。</Text>
      <Textarea id={`persona-${layer}`} rows={15} aria-label={label} aria-describedby={`persona-${layer}-hint`}
        value={value} onChange={event => onChange(event.target.value)} />
      {history.length > 0 && <>
        <CardHeading title="最近的版本" />
        <RecordList label={label + '的最近版本'}>
          {history.map(version => <ListRow key={version.id}>
            <Stack gap="xs">
              <Inline>
                <Badge>{version.source}</Badge>
                <Timestamp value={version.time} label={versionTime(version.time)} />
                <IconButton icon="history" label="用这个版本" size="sm" onClick={() => onRollback(version)} />
              </Inline>
              {version.content ? <Disclosure summary={versionSummary(version.content)}>
                <Text preserve>{version.content}</Text>
              </Disclosure> : <Text>（空）</Text>}
            </Stack>
          </ListRow>)}
        </RecordList>
      </>}
    </Stack>
  </Card>
}

export function LockEditor({ values, drafts, onChange, onRestore, onRetry, onDiscard, undo, onUndo }: {
  values: Record<GrowthLayer, boolean>; drafts?: Partial<Record<GrowthLayer, boolean>>
  onChange: (layer: GrowthLayer, checked: boolean) => void; onRestore: (layer: GrowthLayer) => void
  onRetry: (layer: GrowthLayer) => void; onDiscard: (layer: GrowthLayer) => void; undo?: { layer: GrowthLayer; before: boolean }
  onUndo: (layer: GrowthLayer, before: boolean) => void
}) {
  return <Card>
    <Stack>
      <CardHeading level={2} title="锁定" />
      {growthKeys.map(layer => <SettingRow key={layer} label={`锁定${growthLayers[layer]}`}
        reset={<IconButton icon="reset" label={`锁定${growthLayers[layer]}：恢复默认`} size="sm" onClick={() => onRestore(layer)} />}
        feedback={drafts?.[layer] !== undefined ? <Inline>
          <Text>等待保存</Text>
          <IconButton icon="refresh" label="重试保存" size="sm" onClick={() => onRetry(layer)} />
          <IconButton icon="close" label="放弃修改" size="sm" onClick={() => onDiscard(layer)} />
        </Inline> : undo?.layer === layer && <IconButton icon="undo" label="撤销锁定修改" size="sm" onClick={() => onUndo(layer, undo.before)} />}>
        <Switch aria-label={`锁定${growthLayers[layer]}`} checked={values[layer]} onChange={event => onChange(layer, event.target.checked)} />
      </SettingRow>)}
    </Stack>
  </Card>
}

const grantLabels = { internal: '本机通道', profile: '手动填写', verified: '私聊验证', legacy: '旧关联待核实，当前无维护员权限' }

function OwnerAccounts({ grants, changed, onRevoke }: {
  grants: OwnerGrant[]; changed: boolean; onRevoke: (account: Account) => void
}) {
  useEffect(() => {
    if (window.location.hash === '#owner-accounts') document.getElementById('persona-accounts')?.focus()
  }, [])
  const accounts = new Map<string, Account & { sources: OwnerGrant['source'][] }>()
  for (const { platform, id, source } of grants) {
    const key = JSON.stringify([platform, id])
    const row = accounts.get(key)
    if (row) row.sources.push(source)
    else accounts.set(key, { platform, id, sources: [source] })
  }
  return <Stack gap="xs">
    <CardHeading title="当前维护员授权" />
    <Text>手动列表删掉账号后，独立的私聊验证仍然有效。要撤销该账号的全部授权，请先在下方输入当前密码。</Text>
    {changed && <Text>请先保存或还原设定草稿，再单独撤销授权。</Text>}
    {grants.some(grant => grant.source === 'legacy') && <Text>旧关联缺少验证记录。请到设置页重新验证本人的 QQ，或将自己的账号加入手动列表。已建档的联系人不能手动转移。</Text>}
    {Array.from(accounts, ([key, { platform, id, sources }]) => {
      const label = sources.includes('legacy') ? '移除旧关联' : '撤销全部授权'
      return <Inline key={key}>
        <Text>{platform}:{id}</Text>
        {sources.map(source => <Badge key={source}>{grantLabels[source]}</Badge>)}
        {!sources.includes('internal') && <IconButton icon="ban" label={label + ' ' + platform + ':' + id} type="button" size="sm" variant="danger"
          disabled={changed}
          onClick={() => onRevoke({ platform, id })} />}
      </Inline>
    })}
  </Stack>
}

export function BaselineEditor({ grants, onRevoke, fields, originalGender, pronoun, password, changed, onChange, onPassword, onSave }: {
  grants?: OwnerGrant[]; onRevoke?: (account: Account) => void
  fields: BaselineFields; originalGender: BaselineFields['gender']; pronoun: string; password: string; changed: boolean
  onChange: <Key extends keyof BaselineFields>(key: Key, value: BaselineFields[Key]) => void
  onPassword: (password: string) => void; onSave: (event: FormEvent<HTMLFormElement>) => void
}) {
  return <Card role="region" aria-labelledby="persona-baseline-heading">
    <EditForm onSubmit={onSave} actions={<>
      <Field label="当前密码"><Input type="password" autoComplete="current-password" value={password}
        onChange={event => onPassword(event.target.value)} /></Field>
      <IconButton icon="save" label="保存设定" type="submit" variant="primary" disabled={!changed} />
    </>}>
      <CardHeading level={2} id="persona-baseline-heading" title="设定" status={<Badge>需要密码</Badge>} />
      <Grid columns={2}>
        <Field label="名字"><Input value={fields.name} onChange={event => onChange('name', event.target.value)} /></Field>
        <Field label="昵称"><Input value={fields.aliases} onChange={event => onChange('aliases', event.target.value)} /></Field>
        <Field label="性别"><Select value={fields.gender} onChange={event => onChange('gender', event.target.value as BaselineFields['gender'])}
          options={[...(originalGender === '' ? [{ value: '', label: '旧设定（保持不变）' }] : []),
            ...genders.map(value => ({ value, label: value }))]} /></Field>
        <Field label="生日"><Input placeholder="YYYY-MM-DD" value={fields.birthday} onChange={event => onChange('birthday', event.target.value)} /></Field>
        <Field label={pronoun + '怎么称呼你'}><Input autoComplete="off" value={fields.userName} onChange={event => onChange('userName', event.target.value)} /></Field>
      </Grid>
      <Stack id="owner-accounts" gap="xs">
        <Field label="你的账号" description="每行一个平台:账号，例如 qq:10000。">
          <Textarea id="persona-accounts" rows={4} value={fields.accounts} onChange={event => onChange('accounts', event.target.value)} />
        </Field>
        <NavItem href="/config?focus=qq.account_id">QQ 私聊验证</NavItem>
      </Stack>
      {grants && onRevoke && <OwnerAccounts grants={grants} changed={changed} onRevoke={onRevoke} />}
      <Field label="不变人格" description="用第一人称“我”填写性格、经历、价值观与底线。">
        <Textarea id="persona-immutable" rows={12} value={fields.immutable} onChange={event => onChange('immutable', event.target.value)} />
      </Field>
    </EditForm>
  </Card>
}
