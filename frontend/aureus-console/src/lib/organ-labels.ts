const labels: Record<string, string> = {
  core: '核心',
  planner: '规划器',
  replier: '回复器',
  replyer: '回复器',
  reply: '回复器',
  judge: '判断器',
  summarizer: '总结器',
  summary: '总结器',
  memory: '记忆',
  memory_recall: '记忆召回',
  tools: '工具',
  fast: '快速模型',
  fast_model: '快速模型',
  emoji: '表情',
  emoji_picker: '表情',
  vlm: '视觉',
  vision: '视觉',
  voice: '语音',
  transcription: '语音',
  text_embedding: '文本嵌入',
  image_embedding: '图片嵌入',
  web_search: '网页搜索',
}

/** 器官的面向用户中文名；未知器官保留原始标识，避免猜错含义。 */
export function organLabel(name: string) {
  return labels[name.toLowerCase()] ?? name.toUpperCase()
}
