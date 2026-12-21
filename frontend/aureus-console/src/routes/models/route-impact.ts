import { organLabel } from '../../lib/organ-labels'
import { bindingState } from '../organs/organ-data'
import type { ModelsView } from './models-data'

const reasoningKeys = ['reasoning_effort', 'reasoning', 'thinking', 'thinking_config', 'thinkingConfig']

export function withoutReasoning(params: Record<string, unknown>) {
  const result = { ...params }
  for (const key of reasoningKeys) delete result[key]
  for (const [container, keys] of Object.entries({ output_config: ['effort'], generationConfig: ['thinkingConfig'], extra_body: reasoningKeys })) {
    const source = result[container]
    if (!source || typeof source !== 'object' || Array.isArray(source) || !keys.some(key => Object.hasOwn(source, key))) continue
    const rest = Object.fromEntries(Object.entries(source).filter(([key]) => !keys.includes(key)))
    if (Object.keys(rest).length) result[container] = rest
    else delete result[container]
  }
  return result
}

type BindingView = Pick<ModelsView, 'eligible_models' | 'config'>

export function affectedRoutes(view: BindingView, removed: string[]) {
  return Object.entries(view.config.organs).flatMap(([name, organ]) => {
    if (!organ.models.some(model => removed.includes(model))) return []
    const remaining = organ.models.filter(model => !removed.includes(model) && !bindingState(view, name, model))
    const vision = remaining.some(model => view.config.models.find(item => item.name === model)?.vision)
    const losesVision = !vision && organ.models.some(model => removed.includes(model)
      && !bindingState(view, name, model) && view.config.models.find(item => item.name === model)?.vision)
    const label = organLabel(name)
    const after = remaining.length ? remaining.join(' → ') + (losesVision ? '（失去视觉）' : '') : '无可用路线'
    return [{ name, label, after, remaining }]
  })
}

export function removalMessage(view: BindingView, removed: string[]) {
  const impact = affectedRoutes(view, removed)
  return impact.length ? '将保留失效引用。删除后按顺序剩余的本地路线为 ' +
    impact.map(item => item.label + ' · ' + item.after).join('；') : '未绑定任何器官。'
}
