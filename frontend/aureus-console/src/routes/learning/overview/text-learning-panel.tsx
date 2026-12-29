import { LoadingDots, Badge, Button, ButtonLabel, Card, CardHeading, Checkbox, Disclosure, EmptyState, Field, IconButton, Inline, Input, Metrics,
  NoticeSurface, Progress, Select, Stack, Text, Textarea } from '../../../ui'
import { CollectionNotice } from '../../../ui/Collection'
import { accessRevoked, learningError } from '../api'
import { learningKinds } from './text-learning-data'
import { type TextLearning } from './use-text-learning'

function LearningCandidates({ learning }: { learning: TextLearning }) {
  const targets = accessRevoked(learning.targets.error) ? undefined : learning.targets.data
  const allSelected = learning.available.length > 0 && learning.selectedIndices.length === learning.available.length
  return <Stack>
    <Stack gap="xs">
      <CardHeading level={3} title="学习候选" />
      <Text>导入后可跨会话使用，请去除隐私信息。导入不再调用提取模型。</Text>
    </Stack>
    <Stack gap="sm">
      <Inline aria-label="来源标注" role="group">
        <Button size="sm" variant={!learning.global ? 'primary' : 'default'} aria-pressed={!learning.global}
          disabled={learning.importing} onClick={() => learning.setGlobal(false)}>标注聊天来源</Button>
        <Button size="sm" variant={learning.global ? 'primary' : 'default'} aria-pressed={learning.global}
          disabled={learning.importing} onClick={() => learning.setGlobal(true)}>不标注来源</Button>
      </Inline>
      {!learning.global && <>
        {learning.targets.error && <NoticeSurface tone="danger"><Inline>{learningError(learning.targets.error)}
          <IconButton icon="refresh" label="重新读取聊天" size="sm" onClick={() => void learning.targets.refetch()} /></Inline></NoticeSurface>}
        <Field label={<>来源聊天{learning.targets.isLoading && <LoadingDots inline label="正在读取可用聊天…" />}</>}
          description={learning.kind === 'jargon' ? '可选多个聊天。' : undefined}>
          <Select multiple={learning.kind === 'jargon'} disabled={learning.importing || !targets?.length} aria-busy={learning.targets.isPending}
            value={learning.kind === 'jargon' ? learning.targetIds : learning.targetIds[0] ?? ''}
            onChange={event => learning.setTargetIds(Array.from(event.currentTarget.selectedOptions, option => option.value).filter(Boolean))}
            options={!targets?.length ? [{ value: '', label: learning.targets.isPending ? '' : '暂无可用聊天。' }]
              : [...(learning.kind === 'expression' ? [{ value: '', label: '选择关联的聊天' }] : []),
                ...targets.map(target => ({ value: target.id, label: target.label }))]} />
        </Field>
      </>}
    </Stack>
    <Inline gap="sm">
      <Checkbox label="全选" checked={allSelected}
        disabled={learning.importing || !learning.available.length} onCheckedChange={checked => learning.selectAll(checked)} />
      <Text role="status">已选 {learning.selectedIndices.length} / {learning.available.length} 条</Text>
    </Inline>
    {learning.edited.map((candidate, index) => {
      const saved = learning.importedIndices?.has(index) === true
      return <Card key={index}><Stack gap="sm">
        <Inline gap="sm">
          <Checkbox label={`选择第 ${index + 1} 条候选`} disabled={saved || learning.importing} checked={!saved && learning.selected.has(index)} onCheckedChange={checked => learning.select(index, checked)} />
          {saved && <Badge tone="ok">已导入</Badge>}
        </Inline>
        <Field label={learning.kind === 'expression' ? '适用情境' : '黑话'}><Input value={candidate.title}
          disabled={saved || learning.importing} onChange={event => learning.edit(index, { title: event.currentTarget.value })} /></Field>
        <Field label={learning.kind === 'expression' ? '表达方式' : '含义'}><Textarea value={candidate.description} rows={2}
          disabled={saved || learning.importing} onChange={event => learning.edit(index, { description: event.currentTarget.value })} /></Field>
        {candidate.evidence && <Disclosure summary="查看候选依据"><Text>{candidate.evidence}</Text></Disclosure>}
      </Stack></Card>
    })}
  </Stack>
}

export function TextLearningView({ learning, providers }: { learning: TextLearning; providers: string[] }) {
  const { task, current, running, paused, failed, succeeded, importing } = learning
  const completed = succeeded + failed.length
  const finished = task.chunks.length > 0 && completed === task.chunks.length
  return <Stack>
    {!task.chunks.length && <Field label="学习文段" description={`${learning.text.length.toLocaleString()} / 200,000 字`}>
      <Textarea placeholder="粘贴聊天记录、文章或其他文段…" rows={8} maxLength={200000}
        disabled={learning.preparing} value={learning.text} onChange={event => learning.setText(event.currentTarget.value)} />
    </Field>}
    {task.chunks.length > 0 && <Disclosure summary={`查看 ${task.chunks.length} 段原文`}>
      {task.chunks.map((text, index) => <Stack key={index} gap="xs"><Badge>第 {index + 1} 段</Badge><Text preserve>{text}</Text></Stack>)}
    </Disclosure>}
    {task.chunks.length > 0 && <Stack gap="xs">
      <Text role="status">{running ? paused ? '完成当前段后暂停…' : `正在学习第 ${(current ?? 0) + 1} 段`
        : finished ? failed.length ? '本轮学习结束，部分段落失败' : '学习完成' : completed ? '学习已暂停' : '分段完成，尚未调用模型'}</Text>
      <Progress aria-label="学习进度" value={completed} max={task.chunks.length} />
      <Metrics items={[
      { label: '已处理', value: <>{completed} / {task.chunks.length} 段</> },
      { label: '成功', value: <>{succeeded} 段</> },
      { label: '未处理', value: <>{task.chunks.length - completed} 段</> },
      { label: '候选', value: <>{task.candidates.length} 条</> },
    ]} />
    </Stack>}
    {finished && !failed.length && !task.candidates.length && <EmptyState title={`没有找到可用的${learningKinds[learning.kind]}。`} />}
    {task.candidates.length > 0 && <LearningCandidates learning={learning} />}
    {task.chunks.length > 0 && (!finished || failed.length > 0) && <Stack gap="xs">
      <Text>提取和重试会将原文逐段发给总结模型，可能外传并产生费用。每段调用一次，重试另计。</Text>
      <Inline gap="xs"><Text>可能的服务商</Text>
        {providers.length ? providers.map(name => <Badge key={name}>{name}</Badge>) : <Text>暂无法确认</Text>}
      </Inline>
    </Stack>}
    {failed.length > 0 && <Card aria-label="失败段落"><Stack gap="sm">
      <Inline justify="between"><CardHeading level={3} title={<> 失败段落（{failed.length}）</>} />
        <IconButton icon="refresh" label="重试全部失败段" size="sm" disabled={running} onClick={() => learning.learn(failed)} /></Inline>
      {failed.map(index => {
        const state = task.states[index]
        return <Stack key={index} gap="xs">
          <Inline><Text>第 {index + 1} 段</Text>
            <IconButton icon="refresh" label={`重试第 ${index + 1} 段`} size="sm" disabled={running} onClick={() => learning.learn([index])} /></Inline>
          {state.status === 'failed' && <NoticeSurface tone="danger">{state.error}</NoticeSurface>}
          <Disclosure summary={`查看第 ${index + 1} 段原文`}><Text preserve>{task.chunks[index]}</Text></Disclosure>
        </Stack>
      })}
    </Stack></Card>}
    <CollectionNotice operation="文本学习"
      phase={learning.error ? 'error' : learning.result ? 'success' : 'idle'}
      message={learning.error || learning.result} />
    <Inline>
      {running && <IconButton icon="pause" label="暂停学习" disabled={paused} onClick={learning.pause} />}
      {!running && task.chunks.length > 0 && <IconButton icon="reset" label={finished ? '重新学习' : '更换文段'} disabled={importing} onClick={learning.reset} />}
      {!task.chunks.length ? <IconButton icon="eye" label="本机预览分段" variant="primary" loading={learning.preparing} disabled={!learning.text.trim()}
        onClick={learning.preview} />
        : !finished && <IconButton icon="play" label={running ? '学习中…' : completed ? '继续学习' : '调用模型提取'} variant="primary" loading={running} onClick={() => learning.learn()} />}
      {task.candidates.length > 0 && <Inline gap="xs">
        <IconButton icon="upload" label={`导入所选（${learning.selectedIndices.length}）`} variant="primary"
          loading={importing} disabled={!learning.readyToImport} onClick={learning.importSelected} />
        <ButtonLabel reserve={[`${task.candidates.length} 条`]}>{learning.selectedIndices.length} 条</ButtonLabel>
      </Inline>}
    </Inline>
  </Stack>
}
