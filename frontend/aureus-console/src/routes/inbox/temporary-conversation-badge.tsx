import { Badge } from '../../ui'
import type { ConversationEntry } from './inbox-data'

export function TemporaryConversationBadge({ entry }: { entry: ConversationEntry }) {
  if (!('key' in entry) || !entry.key.temporary_group_id) return null
  return <Badge title={`来源群 ${entry.key.temporary_group_id}`}>群临时</Badge>
}
