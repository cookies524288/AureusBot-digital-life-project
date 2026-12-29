import { IconButton, Disclosure, Field, FormRow, Grid, Inline, Input, Select, Text } from '../../ui'
import { FieldGroup } from '../../ui/Editing'
import { useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'

import { getAuth } from '../../lib/auth'
import { runActiveRequest } from '../../lib/wait'
import { KeyDialog } from '../keys/key-dialog'
import { keysKey, keysWriteKey, keyWriteUncertain, submitKey, type KeyEntry } from '../keys/keys-data'
import { affectedRoutes } from './route-impact'
import { ModelConfirmDialog } from './confirm-dialog'
import type { EditorProps } from './editor'
import { ModelDialog } from './model-dialog'
import { modelsKey, removeModelEntry, saveProvider, type ModelsView, type Protocol, type Provider } from './models-data'

export function ProviderEditor({ before, data, editor }: { editor: EditorProps; before?: Provider; data: ModelsView }) {
  const client = useQueryClient()
  const [source, setSource] = useState(before?.api_key_ref ? `vault:${before.api_key_ref}` : before?.api_key_env ? 'legacy' : '')
  const [entries, setEntries] = useState(data.key_entries.filter(entry => entry.kind === 'api_key'))
  const [keyEditor, setKeyEditor] = useState(false)
  const [keyReceipt, setKeyReceipt] = useState(false)
  const [keyBusy, setKeyBusy] = useState(false)
  const [keyError, setKeyError] = useState('')
  const [uncertain, setUncertain] = useState(false)
  const [remove, setRemove] = useState(false)
  const parent = useRef<HTMLFieldSetElement>(null)
  const defaults = data.defaults.providers
  const selected = entries.find(entry => `vault:${entry.id}` === source)
  const missing = source.startsWith('vault:') && !selected

  function submit(form: HTMLFormElement) {
    const fields = new FormData(form)
    const name = String(fields.get('name')).trim()
    const first = String(fields.get('first') ?? '')
    const provider: Provider = {
      ...before, name, protocol: String(fields.get('protocol')) as Protocol,
      base_url: String(fields.get('base_url')).trim() || null,
      api_key_env: source === 'legacy' ? before?.api_key_env ?? null : null,
      api_key_ref: source.startsWith('vault:') ? source.slice(6) : null,
      timeout_seconds: Number(fields.get('timeout')), max_retry: Number(fields.get('retry')),
    }
    if (first !== '') provider.first_token_timeout_seconds = Number(first)
    else delete provider.first_token_timeout_seconds
    if (!name) { editor.onError('请填写厂商名称。'); return }
    editor.onSave(saveProvider(before, provider), before ? '厂商已保存。' : '厂商已添加。')
  }

  async function createKey(form: HTMLFormElement) {
    const session = getAuth()
    const originalParent = parent.current
    if (!originalParent || session.mode !== 'ready' || client.getQueryData(keysWriteKey)) {
      setKeyError('已有密钥操作正在进行，请稍后重试。')
      return
    }
    const name = String(new FormData(form).get('name') ?? '').trim()
    client.setQueryData(keysWriteKey, true)
    setKeyBusy(true)
    setKeyError('')
    try {
      const receipt = await runActiveRequest(() => submitKey({ type: 'create' }, form), 'save')
      if (getAuth() !== session) return
      void client.invalidateQueries({ queryKey: keysKey, refetchType: 'none' })
      await client.invalidateQueries({ queryKey: modelsKey })
      if (getAuth() !== session) return
      if (parent.current !== originalParent || !originalParent.isConnected || !originalParent.closest('dialog')?.open) return
      const entry: KeyEntry = { id: receipt.id, name, kind: 'api_key' }
      setKeyReceipt(true)
      setEntries(current => [...current, entry])
      setSource(`vault:${entry.id}`)
      setKeyEditor(false)
    } catch (error) {
      if (getAuth() !== session || parent.current !== originalParent) return
      if (keyWriteUncertain(error)) {
        setUncertain(true)
        setKeyError('写入结果未确认，请到密钥库核对。')
        void client.invalidateQueries({ queryKey: keysKey, refetchType: 'none' })
      } else setKeyError(error instanceof Error ? error.message : '密钥写入失败。')
    } finally {
      if (getAuth() === session) {
        client.setQueryData(keysWriteKey, false)
        if (parent.current === originalParent) setKeyBusy(false)
      }
    }
  }

  return <>
    <ModelDialog editor={editor} title={before ? '编辑厂商' : '添加厂商'} onSubmit={submit}
      submitLabel="保存厂商" fieldsetRef={parent} locked={keyBusy || remove}>
      <FieldGroup label="基本信息" hideLabel>
        <Grid columns={2} gap="lg">
          <FormRow label="厂商名称"><Input name="name" defaultValue={before?.name} required /></FormRow>
          <FormRow label="协议"><Select name="protocol" defaultValue={before?.protocol}
            options={data.choices.protocols.map(value => ({ value, label: value }))} /></FormRow>
        </Grid>
        <FormRow label="请求地址"><Input name="base_url" defaultValue={before?.base_url ?? ''} placeholder="留空使用协议默认地址" /></FormRow>
        <FormRow label="密钥来源" error={missing || (source === 'legacy' && before?.api_key_env && data.key_status[before.api_key_env] === false)
          ? '引用的 API key 未配置或已删除' : undefined}>
          <Select value={source} onChange={event => setSource(event.target.value)} options={[
            { value: '', label: '不使用密钥' },
            ...entries.map(entry => ({ value: `vault:${entry.id}`, label: entry.name })),
            ...(before?.api_key_env ? [{ value: 'legacy', label: `环境变量 ${before.api_key_env}` }] : []),
            ...(missing ? [{ value: source, label: '引用的 API key 已删除' }] : []),
          ]} />
        </FormRow>
        <Inline justify="end">
          <IconButton icon="plus" label="新增 API 密钥" title="新增 API 密钥。密钥单独保存，保存厂商后才会关联。"
            onClick={() => { setKeyError(''); setUncertain(false); setKeyEditor(true) }} />
        </Inline>
        {keyReceipt && <Text role="status">新密钥已保存。取消厂商编辑不会删除密钥。</Text>}
      </FieldGroup>
      <Disclosure summary="超时与重试">
        <Grid columns={3} gap="sm">
          <Field label="超时（秒）"><Input name="timeout" type="number" min="1" step="any" required
            defaultValue={before?.timeout_seconds ?? defaults.timeout_seconds} /></Field>
          <Field label="首包超时（秒）"><Input name="first" type="number" min="0" max="120" step="any"
            defaultValue={before?.first_token_timeout_seconds} placeholder="默认值" /></Field>
          <Field label="失败重试次数"><Input name="retry" type="number" min="0" step="1" required
            defaultValue={before?.max_retry ?? defaults.max_retry} /></Field>
        </Grid>
      </Disclosure>
      {before && <Inline justify="end">
        <IconButton icon="trash" label="删除厂商" variant="danger" disabled={editor.readback} onClick={() => setRemove(true)} />
      </Inline>}
    </ModelDialog>
    {remove && before && <ModelConfirmDialog question={`确定要删除厂商「${before.name}」及其模型吗？`}
      impact={affectedRoutes(data, data.config.models.filter(item => item.provider === before.name).map(item => item.name))}
      onCancel={() => setRemove(false)}
      onConfirm={() => {
        const target = before
        setRemove(false)
        editor.onSave(removeModelEntry('providers', target), '厂商已删除。')
      }} />}
    {keyEditor && <KeyDialog action={{ type: 'create' }} apiKeyOnly busy={keyBusy} error={keyError}
      submitDisabled={uncertain}
      onClose={() => setKeyEditor(false)} onSubmit={form => void createKey(form)} />}
  </>
}
