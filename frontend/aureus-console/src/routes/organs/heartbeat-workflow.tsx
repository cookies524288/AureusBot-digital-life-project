import { Card, CardHeading, Grid, Section, Stack, StageRow, Text } from '../../ui'

type Node = { name: string; detail: string; kind?: 'conditional' | 'parallel' | 'loop' | 'terminal' }
const stages: readonly [string, readonly Node[]][] = [
  ['1. 接入与预取', [
    { name: 'QQ 来信 → 平台收件箱', detail: '绑定用户、特别关心及点名消息优先唤醒心跳，空闲时规划器自主翻阅未读会话。', kind: 'conditional' },
    { name: '网页 / 终端来信 → 感知队列', detail: '直接唤醒心跳，内部日程按条件启动任务。', kind: 'conditional' },
    { name: '收下新来信与会话防抖', detail: '识别来源并追加时间线，同会话消息默认 4 秒合并。入队即异步预取启发式召回。' },
  ]],
  ['2. 上下文准备', [
    { name: '媒体与视觉准备', detail: '读取平台缓存，按需使用视觉模型富化消息。', kind: 'conditional' },
    { name: '启发式召回', detail: '由 memory.heuristic_recall_enabled 控制，产出长期记忆、事实召回与人物画像简报。', kind: 'conditional' },
  ]],
  ['3. 会话规划', [
    { name: '规划侧黑话召回', detail: '由 language.recall_enabled 控制，扫描近期消息并注入释义。', kind: 'conditional' },
    { name: '会话规划与情绪判断', detail: '规划器决定是否回复。开启来信情绪判断且精力允许时，规划器在同一次调用中返回判断结果。防抖流式规划最多重开 4 次。' },
    { name: '记忆召回', detail: '规划器按需调用 query_memory，整合全文、向量、知识图谱与重排器。也可用 query_image_memory 查询同图、相似图片和关联记忆。', kind: 'loop' },
    { name: '沉默 / 放弃', detail: '沉默、超时、读取失败或记忆来源变更时记录决定并结束本轮。', kind: 'terminal' },
  ]],
  ['4. 回复生成', [
    { name: '回复侧黑话召回', detail: '按本轮消息与上下文提供释义参考。', kind: 'conditional' },
    { name: '表达方式召回', detail: '优先文本嵌入向量召回，未启用时使用关键词匹配并避开 expression_avoid。', kind: 'conditional' },
    { name: '表情包选图', detail: '按规划意图与情绪并行选择表情包。', kind: 'parallel' },
    { name: '回复器生成文稿与再审', detail: '驳回理由交回规划器重审一次，再次驳回或不完整则静默结束。', kind: 'loop' },
  ]],
  ['5. 投递与沉淀', [
    { name: '风格核查与分段', detail: 'style_guard 核查并按需建议切点、引用与表情位置。' },
    { name: '逐段发回原会话', detail: '首段即时发送，后续按打字时间与随机延迟投递，每段复查权限。', kind: 'conditional' },
    { name: '结束本轮与后台沉淀', detail: '心跳后续拍收回结果，回复、学习、记忆与人物画像按条件后台整理。' },
  ]],
]

const branch = { conditional: '条件', parallel: '并行', loop: '回路', terminal: '终止' }

export function HeartbeatFlow() {
  return <Section aria-labelledby="organ-heartbeat-flow"><Stack>
    <CardHeading title="一轮来信处理" level={2} id="organ-heartbeat-flow" />
    <Grid minItemWidth="15rem" gap="sm">
      {stages.map(([stage, nodes]) => <Card key={stage}>
        <CardHeading title={stage} />
        {nodes.map(node => <StageRow key={node.name} label={node.name} status={node.kind && branch[node.kind]}>
          <Text>{node.detail}</Text>
        </StageRow>)}
      </Card>)}
    </Grid>
  </Stack></Section>
}
