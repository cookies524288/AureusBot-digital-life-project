import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { formatChatDisplayName, formatChatTargetLabel } from '@/lib/chat-display'

interface LearningSource {
  id: string
  chat_name: string
  account_id?: string | null
  target_id?: string | null
  is_group: boolean
}

export function LearningSourceFilter({ label, selected, sources, loading, failed, onChange }: {
  label: string
  selected: string
  sources: LearningSource[]
  loading: boolean
  failed: boolean
  onChange: (source: string) => void
}) {
  const placeholder = failed ? '来源读取失败' : '正在读取来源'
  return (
    <Select value={loading || failed ? '' : selected || 'all'} onValueChange={(value) => onChange(value === 'all' ? '' : value)}
      disabled={loading || failed}>
      <SelectTrigger className="h-8 max-w-full w-[160px]" aria-label={label}
        title="仅筛选维护列表，不改变召回范围">
        <SelectValue placeholder={placeholder} />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value="all">全部来源</SelectItem>
        {sources.map((source) => (
          <SelectItem key={source.id} value={source.id}>
            {[formatChatDisplayName(source.chat_name, source.account_id), formatChatTargetLabel(source)]
              .filter(Boolean).join(' · ')}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
