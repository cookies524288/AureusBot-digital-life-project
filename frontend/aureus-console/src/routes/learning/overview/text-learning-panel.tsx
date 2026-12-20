import { Badge, Button, Card, Disclosure, EmptyState, Field, Inline, Input, NoticeSurface, Progress, Select, Stack, Textarea } from '../../../ui'
import { learningError } from '../api'
import { learningKinds } from './text-learning-data'
import { type TextLearning } from './use-text-learning'

function LearningCandidates({ learning }: { learning: TextLearning }) {
  const allSelected = learning.available.length > 0 && learning.selectedIndices.length === learning.available.length
  return <Stack>
    <div className="learning-section-head">
      <h3>学习候选</h3>
      <p>勾选后可逐条修改。聊天只标注来源，用于管理和去重。符合条件的条目可跨会话使用，不能泄露原聊天隐私。导入不会再次调用提取模型。</p>
    </div>
    <Inline gap="sm" className="learning-toolbar">
      <Inline aria-label="来源标注" role="group">
        <Button size="sm" variant={!learning.global ? 'primary' : 'default'} aria-pressed={!learning.global}
          disabled={learning.importing} onClick={() => learning.setGlobal(false)}>标注聊天来源</Button>
        <Button size="sm" variant={learning.global ? 'primary' : 'default'} aria-pressed={learning.global}
          disabled={learning.importing} onClick={() => learning.setGlobal(true)}>不标注来源</Button>
      </Inline>
      {!learning.global && <>
        {learning.targets.isPending && <p role="status">正在读取可用聊天…</p>}
        {learning.targets.error && <NoticeSurface tone="danger"><Inline>{learningError(learning.targets.error)}
          <Button size="sm" onClick={() => void learning.targets.refetch()}>重新读取聊天</Button></Inline></NoticeSurface>}
        {learning.targets.data?.length === 0 && <EmptyState title="暂无可用聊天。" />}
        {learning.targets.data && learning.targets.data.length > 0 && <Field label="来源聊天"
          description={learning.kind === 'jargon' ? '可选多个聊天。' : undefined}>
          <Select multiple={learning.kind === 'jargon'} disabled={learning.importing}
            value={learning.kind === 'jargon' ? learning.targetIds : learning.targetIds[0] ?? ''}
            onChange={event => learning.setTargetIds(Array.from(event.currentTarget.selectedOptions, option => option.value).filter(Boolean))}>
            {learning.kind === 'expression' && <option value="">选择关联的聊天</option>}
            {learning.targets.data.map(target => <option key={target.id} value={target.id}>{target.label}</option>)}
          </Select>
        </Field>}
      </>}
    </Inline>
    <Inline gap="sm">
      <label className="learning-check"><Input type="checkbox" checked={allSelected}
        disabled={learning.importing || !learning.available.length} onChange={event => learning.selectAll(event.currentTarget.checked)} />全选</label>
      <span role="status">已选 {learning.selectedIndices.length} / {learning.available.length} 条</span>
    </Inline>
    {learning.edited.map((candidate, index) => {
      const saved = learning.importedIndices?.has(index) === true
      return <Card key={index} className="learning-candidate"><Stack gap="sm">
        <Inline gap="sm">
          <label className="learning-check"><Input type="checkbox" disabled={saved || learning.importing} checked={!saved && learning.selected.has(index)}
            onChange={event => learning.select(index, event.currentTarget.checked)} />选择第 {index + 1} 条候选</label>
          {saved && <Badge tone="ok">已导入</Badge>}
        </Inline>
        <Field label={learning.kind === 'expression' ? '适用情境' : '黑话'}><Input value={candidate.title}
          disabled={saved || learning.importing} onChange={event => learning.edit(index, { title: event.currentTarget.value })} /></Field>
        <Field label={learning.kind === 'expression' ? '表达方式' : '含义'}><Textarea value={candidate.description} rows={2}
          disabled={saved || learning.importing} onChange={event => learning.edit(index, { description: event.currentTarget.value })} /></Field>
        {candidate.evidence && <Disclosure summary="查看候选依据"><p>{candidate.evidence}</p></Disclosure>}
      </Stack></Card>
    })}
  </Stack>
}

export function TextLearningView({ learning }: { learning: TextLearning }) {
  const { task, current, running, paused, failed, succeeded, importing } = learning
  const completed = succeeded + failed.length
  const finished = task.chunks.length > 0 && completed === task.chunks.length
  return <Stack>
    {!task.chunks.length && <Field label="学习文段" description={`${learning.text.length.toLocaleString()} / 200,000 字`}>
      <Textarea placeholder="粘贴聊天记录、文章或其他文段…" rows={8} maxLength={200000}
        disabled={learning.preparing} value={learning.text} onChange={event => learning.setText(event.currentTarget.value)} />
    </Field>}
    {!task.chunks.length && <p>在运行 Aureus 的电脑上分段，不调用模型，不写入学习库。</p>}
    {task.chunks.length > 0 && <Disclosure summary={`查看 ${task.chunks.length} 段原文`}>
      {task.chunks.map((text, index) => <p key={index}>第 {index + 1} 段 · {text}</p>)}
    </Disclosure>}
    {task.chunks.length > 0 && <Stack gap="xs">
      <p role="status">{running ? paused ? '完成当前段后暂停…' : `正在学习第 ${(current ?? 0) + 1} 段`
        : finished ? failed.length ? '本轮学习结束，部分段落失败' : '学习完成' : completed ? '学习已暂停' : '分段完成，尚未调用模型'}</p>
      <Progress aria-label="学习进度" value={completed} max={task.chunks.length} />
      <dl className="learning-stats">
        <div className="learning-stat"><dt>已处理</dt><dd>{completed} / {task.chunks.length} 段</dd></div>
        <div className="learning-stat"><dt>成功</dt><dd>{succeeded} 段</dd></div>
        <div className="learning-stat"><dt>失败</dt><dd>{failed.length} 段</dd></div>
        <div className="learning-stat"><dt>候选</dt><dd>{task.candidates.length} 条</dd></div>
      </dl>
    </Stack>}
    {finished && !failed.length && !task.candidates.length && <EmptyState title={`没有找到可用的${learningKinds[learning.kind]}。`} />}
    {task.candidates.length > 0 && <LearningCandidates learning={learning} />}
    {failed.length > 0 && <Card aria-label="失败段落"><Stack gap="sm">
      <Inline justify="between"><h3>失败段落（{failed.length}）</h3>
        <Button size="sm" disabled={running} onClick={() => learning.learn(failed)}>重试全部失败段</Button></Inline>
      {failed.map(index => {
        const state = task.states[index]
        return <Stack key={index} gap="xs">
          <Inline><span>第 {index + 1} 段</span>
            <Button size="sm" disabled={running} onClick={() => learning.learn([index])}>重试第 {index + 1} 段</Button></Inline>
          {state.status === 'failed' && <NoticeSurface tone="danger">{state.error}</NoticeSurface>}
          <Disclosure summary={`查看第 ${index + 1} 段原文`}><p>{task.chunks[index]}</p></Disclosure>
        </Stack>
      })}
    </Stack></Card>}
    {learning.error && <NoticeSurface tone="danger">{learning.error}</NoticeSurface>}
    {learning.result && <NoticeSurface tone="ok">{learning.result}</NoticeSurface>}
    <Inline>
      {running && <Button disabled={paused} onClick={learning.pause}>暂停学习</Button>}
      {!running && task.chunks.length > 0 && <Button disabled={importing} onClick={learning.reset}>{finished ? '重新学习' : '更换文段'}</Button>}
      {!task.chunks.length ? <Button variant="primary" loading={learning.preparing} disabled={!learning.text.trim()}
        onClick={learning.preview}>预览分段</Button>
        : !finished && <Button variant="primary" loading={running} onClick={() => learning.learn()}>
          {running ? '学习中…' : completed ? '继续学习' : '调用模型提取'}</Button>}
      {task.candidates.length > 0 && <Button variant="primary" loading={importing} disabled={!learning.readyToImport}
        onClick={learning.importSelected}>导入所选（{learning.selectedIndices.length}）</Button>}
    </Inline>
  </Stack>
}
