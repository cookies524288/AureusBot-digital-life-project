import { Button, Input, Select, Textarea } from '../../ui'
import { useEffect, useId, useRef, useState } from 'react'

import { ShellIcon } from '../../shell-icons'

export type JsonValue = null | string | number | boolean | JsonValue[] | { [key: string]: JsonValue }
export type JsonObject = { [key: string]: JsonValue }
const types = { string: '文字', number: '数字', boolean: '开关', null: '空', object: '对象', array: '数组' } as const
type ValueType = keyof typeof types
const reserved = ['__proto__', 'constructor', 'prototype']
const core = ['model', 'messages', 'tools', 'stream', 'stream_options', 'timeout', 'num_retries', 'api_base', 'api_key']

export function extraType(value: JsonValue): ValueType {
  return value === null ? 'null' : Array.isArray(value) ? 'array' : typeof value as Exclude<ValueType, 'null' | 'array'>
}

export function convertExtra(value: JsonValue, type: ValueType): JsonValue {
  if (type === 'number') return Number.isFinite(Number(value)) ? Number(value) : 0
  if (type === 'boolean') return Boolean(value)
  if (type === 'null') return null
  if (type === 'object') return extraType(value) === 'object' ? value : {}
  if (type === 'array') return Array.isArray(value) ? value : []
  return value == null ? '' : String(value)
}

export function extraError(value: JsonValue, levels: string[]): string {
  if (extraType(value) !== 'object') return '额外参数必须是 JSON 对象。'
  const object = value as JsonObject
  if (object.reasoning_effort != null && object.reasoning_effort !== ''
    && (typeof object.reasoning_effort !== 'string' || !levels.includes(object.reasoning_effort))) return '请选择有效的思考等级。'
  if (core.some(key => Object.hasOwn(object, key))) return '额外参数不能覆盖核心请求字段。'
  function inspect(item: JsonValue): string {
    if (typeof item === 'number' && !Number.isFinite(item)) return '额外参数的数字必须有限。'
    if (item && typeof item === 'object') {
      if (Object.keys(item).some(key => reserved.includes(key))) return '额外参数不能使用保留字段名。'
      for (const child of Object.values(item)) {
        const error = inspect(child)
        if (error) return error
      }
    }
    return ''
  }
  const error = inspect(object)
  if (error) return error
  return new TextEncoder().encode(JSON.stringify(object)).length > 8192 ? '额外参数最多 8192 字节。' : ''
}

function uniqueKey(object: JsonObject) {
  let key = '字段'
  let count = 1
  while (Object.hasOwn(object, key)) key = `字段${++count}`
  return key
}

function ValueEditor({ value, onChange }: { value: JsonValue; onChange: (value: JsonValue) => void }) {
  const type = extraType(value)
  if (type === 'null') return <span>null</span>
  if (Array.isArray(value)) return <div className="models-extra-node" aria-label="数组参数">
    {value.map((item, index) => <div className="models-extra-row" key={index}>
      <span>第 {index + 1} 项</span>
      <TypedValue value={item} onChange={next => onChange(value.map((entry, position) => position === index ? next : entry))} />
      <Button type="button" aria-label={`删除第 ${index + 1} 项`} onClick={() => onChange(value.filter((_, position) => position !== index))}>删除项</Button>
    </div>)}
    <Button type="button" onClick={() => onChange([...value, ''])}>添加项</Button>
  </div>
  if (type === 'object') {
    const object = value as JsonObject
    return <div className="models-extra-node" aria-label="对象参数">
      {Object.entries(object).map(([name, entry]) => <ObjectRow key={name} name={name} value={entry} object={object} onChange={onChange} />)}
      <Button type="button" onClick={() => onChange({ ...object, [uniqueKey(object)]: '' })}>添加字段</Button>
    </div>
  }
  if (type === 'boolean') return <Select aria-label="参数值" value={String(value)} onChange={event => onChange(event.target.value === 'true')}>
    <option value="true">true</option><option value="false">false</option>
  </Select>
  return <Input aria-label="参数值" type={type === 'number' ? 'number' : 'text'} step={type === 'number' ? 'any' : undefined}
    value={String(value)} onChange={event => onChange(type === 'number' ? Number(event.target.value) : event.target.value)} />
}

function TypedValue({ value, onChange }: { value: JsonValue; onChange: (value: JsonValue) => void }) {
  return <>
    <Select aria-label="参数类型" value={extraType(value)} onChange={event => onChange(convertExtra(value, event.target.value as ValueType))}>
      {(Object.keys(types) as ValueType[]).map(type => <option key={type} value={type}>{types[type]}</option>)}
    </Select>
    <ValueEditor value={value} onChange={onChange} />
  </>
}

function ObjectRow({ name, value, object, onChange }: { name: string; value: JsonValue; object: JsonObject; onChange: (value: JsonValue) => void }) {
  const [key, setKey] = useState(name)
  const [error, setError] = useState('')
  return <div className="models-extra-row" data-parameter={name}>
    <Input aria-label="参数名" value={key} onChange={event => setKey(event.target.value)} onBlur={() => {
      const next = key.trim()
      if (!next || reserved.includes(next) || (next !== name && Object.hasOwn(object, next))) {
        setKey(name); setError('参数名不能为空、重复或使用保留字段名。'); return
      }
      setError('')
      if (next !== name) onChange(Object.fromEntries(Object.entries(object).map(([key, item]) => [key === name ? next : key, item])))
    }} />
    <TypedValue value={value} onChange={next => onChange({ ...object, [name]: next })} />
    <Button type="button" aria-label={`删除参数 ${name}`} onClick={() => onChange(Object.fromEntries(Object.entries(object).filter(([key]) => key !== name)))}>删除参数</Button>
    {error && <p role="alert">{error}</p>}
  </div>
}

export function ExtraParamsEditor({ initial, levels, onApply, onClose }: {
  initial: Record<string, unknown>; levels: string[]; onApply: (value: JsonObject) => void; onClose: () => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const id = useId()
  const [working, setWorking] = useState<JsonObject>(() => structuredClone(initial) as JsonObject)
  const [mode, setMode] = useState<'visual' | 'json'>('visual')
  const [raw, setRaw] = useState('')
  const [syntax, setSyntax] = useState('')
  const error = syntax || extraError(working, levels)
  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])
  return <dialog closedby="any" ref={dialog} className="ui-dialog models-editor models-extra-editor" aria-labelledby={id} onCancel={event => { event.preventDefault(); onClose() }}>
    <div className="models-model-shell">
      <header className="models-model-head"><h2 id={id}>编辑额外参数</h2>
        <Button type="button" aria-label="关闭额外参数" onClick={onClose}><ShellIcon name="close" /></Button></header>
      <div className="models-model-body models-extra-body">
        <div className="models-extra-tabs">
          <Button type="button" aria-pressed={mode === 'visual'} onClick={() => { if (!syntax) setMode('visual') }}>可视化编辑</Button>
          <Button type="button" aria-pressed={mode === 'json'} onClick={() => {
            if (mode !== 'json') { setRaw(JSON.stringify(working, null, 2)); setMode('json') }
          }}>JSON 编辑</Button>
        </div>
        {error && <p role="alert" className="models-model-error">{error}</p>}
        {mode === 'visual' ? <ValueEditor value={working} onChange={value => setWorking(value as JsonObject)} />
          : <label>额外参数 JSON<Textarea aria-label="额外参数 JSON" rows={14} value={raw} spellCheck={false} onChange={event => {
            const text = event.target.value
            setRaw(text)
            try {
              const value: JsonValue = JSON.parse(text || '{}')
              if (extraType(value) !== 'object') throw new Error()
              setWorking(value as JsonObject); setSyntax('')
            } catch { setSyntax('JSON 格式不对，顶层必须是对象，请检查括号、引号和逗号。') }
          }} /></label>}
        <pre aria-label="额外参数预览">{syntax ? '' : JSON.stringify(working, null, 2)}</pre>
      </div>
      <footer className="models-model-foot">
        <Button type="button" onClick={onClose}>取消参数修改</Button>
        <Button type="button" variant="primary" disabled={Boolean(error)} onClick={() => onApply(structuredClone(working))}>应用额外参数</Button>
      </footer>
    </div>
  </dialog>
}
