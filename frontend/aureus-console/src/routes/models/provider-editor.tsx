import { Button, Input, Select } from '../../ui'
import { useQueryClient } from '@tanstack/react-query'
import { useRef, useState, type FormEvent } from 'react'

import { getAuth } from '../../lib/auth'
import { runActiveRequest } from '../../lib/wait'
import { KeyDialog } from '../keys/key-dialog'
import { keysKey, keysWriteKey, submitKey, type KeyEntry } from '../keys/keys-data'
import { removalMessage } from './route-impact'
import { ModelConfirmDialog } from './confirm-dialog'
import type { EditorProps } from './editor'
import { ModelDialog } from './model-dialog'
import { modelsKey, removeModelEntry, saveProvider, type ModelsView, type Protocol, type Provider } from './models-data'

export function ProviderEditor({ before, data, ...editor }: EditorProps & { before?: Provider; data: ModelsView }) {
  const client = useQueryClient()
  const [source, setSource] = useState(before?.api_key_ref ? `vault:${before.api_key_ref}` : before?.api_key_env ? 'legacy' : '')
  const [entries, setEntries] = useState(data.key_entries.filter(entry => entry.kind === 'api_key'))
  const [keyEditor, setKeyEditor] = useState(false)
  const [keyReceipt, setKeyReceipt] = useState(false)
  const [keyBusy, setKeyBusy] = useState(false)
  const [keyError, setKeyError] = useState('')
  const [remove, setRemove] = useState(false)
  const parent = useRef<HTMLFieldSetElement>(null)
  const defaults = data.defaults.providers
  const selected = entries.find(entry => `vault:${entry.id}` === source)
  const missing = source.startsWith('vault:') && !selected

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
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
      if (!receipt.id) { setKeyError('已收到保存回执，但未返回密钥引用。请在密钥库核对。'); return }
      const entry: KeyEntry = { id: receipt.id, name, kind: 'api_key' }
      setKeyReceipt(true)
      setEntries(current => [...current, entry])
      setSource(`vault:${entry.id}`)
      setKeyEditor(false)
    } catch (error) {
      if (getAuth() === session && parent.current === originalParent) setKeyError(error instanceof Error ? error.message : '密钥写入失败。')
    } finally {
      if (getAuth() === session) {
        client.setQueryData(keysWriteKey, false)
        if (parent.current === originalParent) setKeyBusy(false)
      }
    }
  }

  return <>
    <ModelDialog {...editor} title={before ? '编辑厂商' : '添加厂商'} onSubmit={submit} actions={!remove && <>
      <Button type="button" disabled={editor.busy} onClick={editor.onClose}>取消</Button>
      <Button type="submit" variant="primary" disabled={editor.busy || editor.readback}>保存厂商</Button>
    </>}>
      <fieldset ref={parent} disabled={editor.busy || keyBusy || remove} className="models-model-fields">
        <section className="models-model-section" aria-label="基本信息"><h3>基本信息</h3>
          <div className="models-model-grid">
            <label><span>厂商名称</span><Input name="name" defaultValue={before?.name} required autoFocus /></label>
            <label><span>协议</span><Select name="protocol" defaultValue={before?.protocol}>{data.choices.protocols.map(value => <option key={value}>{value}</option>)}</Select></label>
          </div>
          <div className="models-model-grid"><div className="models-model-full">
            <label><span>请求地址</span><Input name="base_url" defaultValue={before?.base_url ?? ''} placeholder="留空使用该协议默认地址" /></label>
          </div></div>
        </section>
        <section className="models-model-section" aria-label="密钥与连接">
          <div className="models-model-section-head"><div><h3>密钥与连接</h3>
            <span className="models-model-hint">只保存密钥名称；原文在密钥库或环境变量里</span></div></div>
          <div className="models-model-grid">
            <label><span>密钥来源</span><Select value={source} onChange={event => setSource(event.target.value)}>
              <option value="">不使用密钥</option>
              {entries.map(entry => <option key={entry.id} value={`vault:${entry.id}`}>{entry.name}</option>)}
              {before?.api_key_env && <option value="legacy">环境变量 · {before.api_key_env}</option>}
              {missing && <option value={source}>引用的 API key 已删除</option>}
            </Select></label>
            <label><span>超时（秒）</span><Input name="timeout" type="number" min="1" step="any" required defaultValue={before?.timeout_seconds ?? defaults.timeout_seconds} /></label>
            <label><span>首包超时（秒）</span><Input name="first" type="number" min="0" max="120" step="any" defaultValue={before?.first_token_timeout_seconds} placeholder="留空使用默认值" /></label>
            <label><span>失败重试次数</span><Input name="retry" type="number" min="0" step="1" required defaultValue={before?.max_retry ?? defaults.max_retry} /></label>
          </div>
          <div className="models-actions">
            <p role="status">{!source ? '未使用密钥' : missing || (source === 'legacy' && before?.api_key_env && data.key_status[before.api_key_env] === false)
              ? '引用的 API key 未配置或已删除' : selected ? 'API key 已配置' : '环境变量引用'}</p>
            {keyReceipt && <p role="status">新密钥已单独存入密钥库。厂商引用仍是草稿，取消厂商编辑不会删除密钥。</p>}
            <p>新增密钥会独立保存。请再保存厂商以应用引用。</p>
            <Button type="button" className="models-model-small" onClick={() => { setKeyError(''); setKeyEditor(true) }}>新增 API 密钥</Button>
          </div>
        </section>
      </fieldset>
      {before && !remove && <section className="models-model-section">
        <div className="models-actions models-actions-end">
          <Button type="button" variant="danger" disabled={editor.busy} onClick={() => setRemove(true)}>删除厂商</Button>
        </div>
      </section>}
    </ModelDialog>
    {remove && before && <ModelConfirmDialog message={`确定要删除厂商「${before.name}」及其模型吗？${removalMessage(data, data.config.models.filter(item => item.provider === before.name).map(item => item.name))}`}
      onCancel={() => setRemove(false)}
      onConfirm={() => {
        const target = before
        setRemove(false)
        editor.onSave(removeModelEntry('providers', target), '厂商已删除。')
      }} />}
    {keyEditor && <KeyDialog action={{ type: 'create' }} apiKeyOnly busy={keyBusy} error={keyError}
      onClose={() => setKeyEditor(false)} onSubmit={form => void createKey(form)} />}
  </>
}
