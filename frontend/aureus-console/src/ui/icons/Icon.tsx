import { useState, useSyncExternalStore } from 'react'

import { getIconOverride, ICON_PATHS, subscribeIcons, type IconName, type IconOverride, type ShellIconName } from './registry'

export interface IconProps {
  name: IconName
  className?: string
  label?: string
}

type IconAppearance = Pick<IconProps, 'name' | 'label'> & { className: string }

function BuiltinIcon({ name, className, label }: IconAppearance) {
  return <svg className={className} role={label ? 'img' : undefined} aria-label={label} aria-hidden={!label || undefined}
    viewBox="0 0 16 16" fill="currentColor" fillRule="evenodd" shapeRendering="crispEdges"><path d={ICON_PATHS[name]} /></svg>
}

function ExternalIcon({ name, className, label, override }: IconAppearance & { override: IconOverride }) {
  const [failed, setFailed] = useState(false)
  const handleError = () => setFailed(true)
  if (failed) return <BuiltinIcon name={name} className={className} label={label} />
  if (override.mode === 'image') {
    return <img className={className} src={override.src} alt={label ?? ''} onError={handleError} style={{ objectFit: 'contain' }} />
  }

  // CSS 遮罩不派发加载错误，复用同一资源的 img 让两种模式都能回退。
  return <span className={className} role={label ? 'img' : undefined} aria-label={label} aria-hidden={!label || undefined}
    style={{ backgroundColor: 'currentColor', maskImage: `url(${JSON.stringify(override.src)})`, maskSize: 'contain', maskPosition: 'center', maskRepeat: 'no-repeat' }}>
    <img src={override.src} alt="" hidden onError={handleError} />
  </span>
}

export function Icon({ name, className, label }: IconProps) {
  const override = useSyncExternalStore(subscribeIcons, () => getIconOverride(name), () => getIconOverride(name))
  const iconClass = className ? `ui-icon ${className}` : 'ui-icon'
  if (!override) return <BuiltinIcon name={name} className={iconClass} label={label} />
  return <ExternalIcon key={`${name}:${override.mode}:${override.src}`} name={name} className={iconClass} label={label} override={override} />
}

export function ShellIcon({ name }: { name: ShellIconName }) {
  return <Icon name={name} className="shell-icon" />
}
