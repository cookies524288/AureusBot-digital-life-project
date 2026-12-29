import { useState } from 'react'

import { AppShell, ThemeSwitch } from '../AppShell'
import { IconButton } from '../Button'
import { Text } from '../Composites'
import { TileLinks } from '../Dashboard'
import { Destination } from '../NavItem'
import { Dialog } from '../Dialog'
import { Stack } from '../Stack'
import { WindowBar } from '../WindowBar'

/** Local destinations and window commands keep the preview independent of the host. */
export function ShellSample() {
  const [page, select] = useState('books')
  const [maximized, maximize] = useState(false)
  const [dark, setDark] = useState(false)
  const [receipt, setReceipt] = useState('')
  return <Stack>
    <WindowBar maximized={maximized} onToggleMaximized={() => maximize(!maximized)}
      onOpenFolder={() => setReceipt('打开根目录')} onInformation={() => setReceipt('源码与许可')}
      onBack={page === 'notes' ? () => select('books') : undefined}
      onForward={page === 'books' ? () => select('notes') : undefined}
      onHide={() => setReceipt('关闭到托盘')} onMinimize={() => setReceipt('最小化')} />
    <AppShell navigation={{
      home: { to: 'books', name: '阅读', label: '阅读首页' },
      sections: [['', [['books', '书架', 'home'], ['notes', '笔记', 'memory']]]],
      commands: [{ label: '归档', icon: 'folder', onSelect: () => setReceipt('笔记已归档'), disabled: page !== 'notes' }],
      current: page, onSelect: select,
    }} route={{ destination: page, resolved: page, name: page }}>
      <Stack>
        <Text>{page === 'books' ? '书架上有三本待读' : '两篇笔记待归档'}</Text>
        <ThemeSwitch dark={dark} onToggle={() => { setDark(!dark); setReceipt(dark ? '浅色主题' : '深色主题') }} />
        <Text role="status">{receipt}</Text>
      </Stack>
    </AppShell>
  </Stack>
}

export function ShellExamples() {
  const [open, setOpen] = useState(false)
  const [receipt, preview] = useState('')
  const linkPreview = (name: string) => (event: React.MouseEvent) => {
    event.preventDefault()
    preview('预览' + name)
  }
  return <>
    <IconButton icon="eye" label="预览导航与窗口" onClick={() => setOpen(true)} />
    <Dialog title="导航与窗口" open={open} onOpenChange={setOpen}
      actions={<IconButton icon="close" label="退出预览" onClick={() => setOpen(false)} />}>
      {open && <>
        <ShellSample />
        <Stack onAuxClickCapture={event => event.preventDefault()}>
          <Destination to="." preload={false} onClick={linkPreview('书架')}>示例书架</Destination>
          <Stack onClickCapture={linkPreview('笔记')}>
            <TileLinks label="示例导航卡片" items={[{ to: '.', icon: 'memory', label: '示例笔记' }]} />
          </Stack>
          <Text role="status">{receipt}</Text>
        </Stack>
      </>}
    </Dialog>
  </>
}
