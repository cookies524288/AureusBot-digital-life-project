import { useState } from 'react'

import { IconButton } from '../Button'
import { Stack } from '../Stack'
import { Text } from '../Composites'
import { QQMark } from '../icons/marks'
import { RecordList } from '../ListRow'
import { Avatar, DirectoryItem, InteractionNotice, MediaPreview, DesktopIcon, ShortcutGrid,
  ThreadActions, ThreadActivity, ThreadHeading, ThreadLayout } from '../threads'

export function InboxExamples() {
  const [open, setOpen] = useState(false)
  const [alternate, setAlternate] = useState(false)
  const [failed, setFailed] = useState(true)
  const [read, setRead] = useState(false)
  const [preview, setPreview] = useState(false)
  return <Stack>
    <ShortcutGrid>
      <DesktopIcon name="example" label="打开会话示例" hint="右键或长按显示其他操作" onOpen={() => setOpen(true)}
        onAlternate={() => setAlternate(value => !value)}><QQMark />会话</DesktopIcon>
    </ShortcutGrid>
    {alternate && <Text>其他操作</Text>}
    <ThreadLayout label="会话列表" active="周末计划" showThread={open} directory={
      <RecordList label="讨论组">
        <DirectoryItem selected name="周末计划" preview="明天见" unread={read ? 0 : 3} time="19:50"
          avatar={<Avatar initial="周" />} onSelect={() => setOpen(true)} />
      </RecordList>}>
      <ThreadHeading title="周末计划" detail="3 人" onBack={() => setOpen(false)} />
      <ThreadActions><IconButton icon="check" label={read ? '已读' : '标为已读'} disabled={read} onClick={() => setRead(true)} /></ThreadActions>
      <InteractionNotice actor="小周" action="邀请" target="小吴" suffix="参加" />
      <ThreadActivity label="讨论记录" status="实时" title="最新活动">{read ? '已读' : '3 条未读'}</ThreadActivity>
    </ThreadLayout>
    <MediaPreview label="图片示例" open={preview} onOpenChange={setPreview} onRetry={() => setFailed(false)}
      src={failed ? undefined : '/assets/organ-tile.png'}
      error={failed ? '读取失败' : undefined} caption="器官面板底纹" />
  </Stack>
}
