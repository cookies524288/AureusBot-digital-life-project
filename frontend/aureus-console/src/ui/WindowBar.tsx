import { IconButton } from './Button'

export interface WindowBarProps {
  maximized: boolean
  onOpenFolder: () => void
  onBack?: () => void
  onForward?: () => void
  onInformation: () => void
  onMinimize: () => void
  onToggleMaximized: () => void
  onHide: () => void
}

/** Only the blank area between action groups belongs to the native drag region. */
export function WindowBar({ maximized, onOpenFolder, onBack, onForward, onInformation, onMinimize,
  onToggleMaximized, onHide }: WindowBarProps) {
  return <header className="desktop-titlebar" aria-label="窗口操作">
    <IconButton variant="ghost" icon="folder" label="打开根目录" onClick={onOpenFolder} />
    <IconButton variant="ghost" icon="chevronRight" className="desktop-back" label="后退"
      disabled={!onBack} onClick={onBack} />
    <IconButton variant="ghost" icon="chevronRight" label="前进"
      disabled={!onForward} onClick={onForward} />
    <IconButton variant="ghost" icon="info" label="源码与许可" aria-haspopup="dialog" onClick={onInformation} />
    <div className="desktop-drag" aria-hidden="true" />
    <IconButton variant="ghost" icon="minimize" label="最小化" onClick={onMinimize} />
    <IconButton variant="ghost" icon={maximized ? 'restore' : 'maximize'} label={maximized ? '还原窗口' : '最大化'}
      onClick={onToggleMaximized} />
    <IconButton variant="ghost" icon="close" label="关闭到托盘" onClick={onHide} />
  </header>
}
