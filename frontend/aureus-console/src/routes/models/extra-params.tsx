import { Badge, Button, Card, Dialog, Grid, DecisionButton, IconButton, Inline, Input, Select, Stack, Text, Textarea } from '../../ui'
import { FieldHeading } from '../../ui/Editing'
import { SourceBlock } from '../../ui/editors'
import { useId, useState } from 'react'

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
  if (type === 'null') return <Text>null</Text>
  if (Array.isArray(value)) return <Stack role="group" aria-label="数组参数">
    {value.map((item, index) => <Stack role="group" aria-label={`第 ${index + 1} 项`} key={index}>
      <Inline justify="between">
        <Text>第 {index + 1} 项</Text>
        <IconButton icon="trash" label={`删除第 ${index + 1} 项`} type="button"
          onClick={() => onChange(value.filter((_, position) => position !== index))} />
      </Inline>
      <TypedValue value={item} onChange={next => onChange(value.map((entry, position) => position === index ? next : entry))} />
    </Stack>)}
    <Inline justify="end"><IconButton icon="plus" label="添加项" type="button" onClick={() => onChange([...value, ''])} /></Inline>
  </Stack>
  if (type === 'object') {
    const object = value as JsonObject
    return <Stack role="group" aria-label="对象参数">
      {Object.entries(object).map(([name, entry]) => <ObjectRow key={name} name={name} value={entry} object={object} onChange={onChange} />)}
      <Inline justify="end"><IconButton icon="plus" label="添加字段" type="button" onClick={() => onChange({ ...object, [uniqueKey(object)]: '' })} /></Inline>
    </Stack>
  }
  if (type === 'boolean') return <Select aria-label="参数值" value={String(value)} onChange={event => onChange(event.target.value === 'true')}
    options={[{ value: 'true', label: 'true' }, { value: 'false', label: 'false' }]} />
  return <Input aria-label="参数值" type={type === 'number' ? 'number' : 'text'} step={type === 'number' ? 'any' : undefined}
    value={String(value)} onChange={event => onChange(type === 'number' ? Number(event.target.value) : event.target.value)} />
}

function TypedValue({ value, onChange }: { value: JsonValue; onChange: (value: JsonValue) => void }) {
  return <>
    <Select aria-label="参数类型" value={extraType(value)} onChange={event => onChange(convertExtra(value, event.target.value as ValueType))}
      options={Object.entries(types).map(([value, label]) => ({ value, label }))} />
    <ValueEditor value={value} onChange={onChange} />
  </>
}

function ObjectRow({ name, value, object, onChange }: { name: string; value: JsonValue; object: JsonObject; onChange: (value: JsonValue) => void }) {
  const [key, setKey] = useState(name)
  const [error, setError] = useState('')
  return <Stack role="group" aria-label={name} data-parameter={name}>
    <Input aria-label="参数名" value={key} onChange={event => setKey(event.target.value)} onBlur={() => {
      const next = key.trim()
      if (!next || reserved.includes(next) || (next !== name && Object.hasOwn(object, next))) {
        setKey(name); setError('参数名不能为空、重复或使用保留字段名。'); return
      }
      setError('')
      if (next !== name) onChange(Object.fromEntries(Object.entries(object).map(([key, item]) => [key === name ? next : key, item])))
    }} />
    <TypedValue value={value} onChange={next => onChange({ ...object, [name]: next })} />
    <Inline justify="end">
      <IconButton icon="trash" label={`删除参数 ${name}`} type="button"
        onClick={() => onChange(Object.fromEntries(Object.entries(object).filter(([key]) => key !== name)))} />
    </Inline>
    {error && <Text role="alert">{error}</Text>}
  </Stack>
}

export function ExtraParamsEditor({ initial, levels, onApply, onClose }: {
  initial: Record<string, unknown>; levels: string[]; onApply: (value: JsonObject) => void; onClose: () => void
}) {
  const [working, setWorking] = useState<JsonObject>(() => structuredClone(initial) as JsonObject)
  const [mode, setMode] = useState<'visual' | 'json'>('visual')
  const [raw, setRaw] = useState('')
  const [syntax, setSyntax] = useState('')
  const jsonId = useId()
  const error = syntax || extraError(working, levels)
  return <Dialog open nested size="wide" title="编辑额外参数" bodyLabel="额外参数内容" onOpenChange={onClose}
    headerAction={<IconButton label="关闭额外参数" icon="close" onClick={onClose} />}
    actions={<>
      <DecisionButton choice="cancel" label="取消参数修改" onClick={onClose} />
      <DecisionButton choice="confirm" label="应用额外参数" variant="primary" disabled={Boolean(error)} onClick={() => onApply(structuredClone(working))} />
    </>}>
    <Stack>
      <Inline>
        <Button variant={mode === 'visual' ? 'primary' : 'default'} aria-pressed={mode === 'visual'}
          disabled={Boolean(syntax)} onClick={() => setMode('visual')}>可视化编辑</Button>
        <Button variant={mode === 'json' ? 'primary' : 'default'} aria-pressed={mode === 'json'} onClick={() => {
          if (mode !== 'json') { setRaw(JSON.stringify(working, null, 2)); setMode('json') }
        }}>JSON 编辑</Button>
      </Inline>
      <Grid columns={2}>
        <Stack gap="xs">
          {mode === 'visual' ? <Text>编辑</Text> : <FieldHeading label="编辑" htmlFor={jsonId}
            actions={<Badge tone={error ? 'danger' : 'ok'}>{error ? '无效' : '有效'}</Badge>} />}
          {mode === 'visual' ? <ValueEditor value={working} onChange={value => setWorking(value as JsonObject)} />
            : <Textarea id={jsonId} source aria-label="额外参数 JSON" rows={14} value={raw} spellCheck={false}
              aria-invalid={Boolean(error)} aria-describedby={error ? `${jsonId}-error` : undefined} onChange={event => {
              const text = event.target.value
              setRaw(text)
              try {
                const value: JsonValue = JSON.parse(text || '{}')
                if (extraType(value) !== 'object') throw new Error()
                setWorking(value as JsonObject); setSyntax('')
              } catch { setSyntax('JSON 须为完整对象，请检查括号、引号和逗号。') }
            }} />}
          {error && <Text id={`${jsonId}-error`} role="alert">{error}</Text>}
        </Stack>
        <Stack gap="xs" role="region" aria-label="额外参数预览">
          <Text>预览</Text>
          <Card variant="preview">
            {!syntax && <SourceBlock>{JSON.stringify(working, null, 2)}</SourceBlock>}
          </Card>
        </Stack>
      </Grid>
    </Stack>
  </Dialog>
}
