import { useState } from 'react'

import { DownloadButton, Field, IconButton, Inline, Input, RegionFeedback, TaskPage, Text } from '..'
import { LoginMark } from '../icons/marks'

export function TaskExamples() {
  const [done, finish] = useState(false)
  const [error, setError] = useState('')
  const [preview, show] = useState(false)
  return <TaskPage title="整理书签" mark={<LoginMark />} onSubmit={event => {
    event.preventDefault()
    const name = String(new FormData(event.currentTarget).get('folder') ?? '').trim()
    if (!name) return setError('请输入文件夹名称')
    setError('')
    finish(!done)
  }} actions={<Inline onClickCapture={event => { event.preventDefault(); show(true) }}
    onAuxClickCapture={event => event.preventDefault()}>
    <DownloadButton href="#" label="下载书签示例" />
    {preview && <Text role="status">下载预览已完成</Text>}
  </Inline>}>
    <Text role="status">{done ? '已归档' : '2 个书签待归档'}</Text>
    <Field label="文件夹"><Input name="folder" defaultValue="待读" readOnly={done} /></Field>
    <RegionFeedback operation="校验名称" announcement="alert" phase={error ? 'error' : 'idle'} message={error} />
    <IconButton icon={done ? 'undo' : 'archive'} label={done ? '撤销归档' : '归档'} type="submit" />
  </TaskPage>
}
