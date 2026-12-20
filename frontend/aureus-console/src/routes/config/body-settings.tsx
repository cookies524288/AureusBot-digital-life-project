import { useQuery } from '@tanstack/react-query'
import { queryKeys } from '../../lib/query'
import { typedGet } from '../../lib/typed-api'
import { Button } from '../../ui'
import type { ConfigField } from './config-data'

type Values = Record<string, unknown>
type Energy = { daily_quota?: number | null; optional_ceiling?: number | null; month_remaining?: number | null }
const monthlyKey = 'safety.monthly_token_limit'

export function energySummary(values: Values, signs?: Energy | null) {
  const limit = values[monthlyKey]
  const monthly = limit === null ? '月度不限' : '每月上限 ' + limit + ' Token'
  if (!values['body.energy_enabled']) return monthly + '。精力调节已关，不做每日预留，月度限制仍由全站执行。'
  if (limit === null) return '月度不限，没有固定的每日额度和用户预留量。'
  const { daily_quota: quota, optional_ceiling: ceiling, month_remaining: remaining } = signs ?? {}
  if (remaining === 0) return monthly + '。本月额度已用尽，预留也不能再用于新调用。'
  const fraction = Number(values['body.user_reserve_fraction']).toLocaleString('zh-CN', { style: 'percent', maximumFractionDigits: 5 })
  const intro = monthly + '，用户预留比例 ' + fraction + '。'
  if (quota == null || ceiling == null || remaining == null) return intro + '暂无精力读数，无法确认今日预留量。'
  return intro + '本月剩余 ' + remaining + ' Token。今日额度 ' + quota + '，累计用量达到 ' + ceiling
    + ' 时停止可选调用。为用户预留 ' + (quota - ceiling) + ' Token，实际可用量还取决于已发生的调用。'
}

function EnergySummary({ values }: { values: Values }) {
  const query = useQuery({ queryKey: [...queryKeys.overview, 'snapshot'],
    queryFn: ({ signal }) => typedGet('/api/overview', { signal }),
    enabled: values['body.energy_enabled'] === true && values[monthlyKey] != null })
  const signs = query.isError ? null : query.data?.vital_signs
  return <p role="status">当前运行 · {energySummary(values, signs)}</p>
}

export function EmotionSequence({ values }: { values: Values }) {
  const judge = values['judge.enabled'] === true
  const reactions = values['hormones.enabled'] === true && ['joy', 'hurt', 'anger', 'surprise']
    .some(kind => values['hormones.' + kind + '_enabled'] === true)
  const empathy = !values['empathy.enabled'] ? '已关' : !judge ? '缺少来信判断'
    : !reactions ? '缺少激素反应' : '需能核对原消息和对象'
  return <>
    <p>当前运行 · 来信判断{judge ? '已开' : '已关'} → 共情（{empathy}） → 短期激素反应{reactions ? '已开' : '已关'}
      {' → '}长期心情{values['mood.enabled'] ? '已开' : '已关'} → 情绪影响表达{values['body.emotion_expression_coupling_enabled'] ? '已开' : '已关'}</p>
    <details className="cfg-advanced"><summary>哪些来信会影响情绪和表达？</summary>
      <p>只判断新来信。定时回看、子代理回调和压力调整后处于低电量或透支保护的回合不判断。共情还要求相应反应开启，且证据仍在关注范围内。</p>
      <p>关闭共情仍可回应直接刺激。关闭激素后，已有影响会随心情逐渐减弱。表达快慢、表情和分段还可受会话心流影响。身体状态提示只管告诉模型哪些信息。</p>
      {values['mood.enabled'] === true && <p>心情低于 {String(values['mood.cautious_below'])} 时进入谨慎，高于 {String(values['mood.recover_above'])} 才退出。恰好相等时维持原状态。谨慎只会减少原本可用的主动联系和探索份额。</p>}
    </details>
  </>
}

export function BodyTopic({ keys, fields, pending, roleplay, locate }: {
  keys: string[]; fields: ConfigField[]; pending: Values; roleplay?: boolean; locate: (field: ConfigField) => void
}) {
  const values = { ...Object.fromEntries(fields.map(field => [field.key, field.original])), ...pending }
  if (keys.includes('body.energy_enabled')) {
    const monthly = fields.find(field => field.key === monthlyKey)
    return monthly && <>
      {roleplay
        ? <p>当前处于扮演模式，身体信号和每日精力预留停用。全站月度限制仍然生效。</p>
        : <EnergySummary values={values} />}
      <Button size="sm" type="button" onClick={() => locate(monthly)}>查看全站每月 Token 额度</Button>
    </>
  }
  if (keys.includes('feedback.enabled')) return <p>当前运行 · {values['feedback.enabled']
    ? '记录明确的行动结果以估算信心。样本少时估计值向 0.5 靠拢。'
    : '不记录或使用行动结果估算信心。'}
    {!roleplay && values['feedback.enabled'] && values['mood.enabled'] ? '成功和失败也会影响心情。' : '成功和失败的心情增减量不生效。'}
    这不会直接设定回复概率。</p>
  if (!keys.includes('judge.enabled')) return null
  if (roleplay) return <p>当前处于扮演模式，来信判断{values['judge.enabled'] ? '已开' : '已关'}。共情反应、激素、心情和情绪表达调节停用。</p>
  return <EmotionSequence values={values} />
}
