import { useNavigate, useRouter, useSearch } from '@tanstack/react-router'
import { lazy, Suspense, useEffect, useRef } from 'react'
import { focusAfterRouteEntrance } from '../../lib/route-focus'
import { currentTheme } from '../../lib/theme'
import { Button, LoadingDots, SettingsPage } from '../../ui'
import { Icon } from '../../ui/icons/Icon'
import RuntimeSettings from './settings'

const DesignGallery = lazy(() => import('../../ui/gallery/DesignGallery')
  .then(module => ({ default: module.DesignGallery })))
const PluginExamples = lazy(() => import('../../plugins/gallery/PluginExamples')
  .then(module => ({ default: module.PluginExamples })))

function GalleryPage({ onBack }: { onBack: () => void }) {
  const heading = useRef<HTMLHeadingElement>(null)
  const headingId = 'config-gallery-title'
  useEffect(() => {
    if (heading.current) return focusAfterRouteEntrance(heading.current)
  }, [])
  return <SettingsPage title="部件与动效预览" headingId={headingId} headingRef={heading}
    actions={<Button size="sm" aria-label="返回基础设置" onClick={onBack}><Icon name="chevronLeft" />返回基础设置</Button>}>
    <Suspense fallback={<LoadingDots label="正在加载部件与动效预览…" />}>
      <DesignGallery labelledBy={headingId} initialTheme={currentTheme()} inheritTheme pluginPreview={<PluginExamples />} />
    </Suspense>
  </SettingsPage>
}

export default function ConfigPage() {
  const navigate = useNavigate()
  const router = useRouter()
  const { focus, preview } = useSearch({ strict: false })
  const gallery = preview === 'gallery'

  function openGallery() {
    void navigate({ to: '/config', search: { preview: 'gallery' }, state: { galleryFromSettings: true } })
  }

  function returnToSettings() {
    if (router.history.location.state.galleryFromSettings) router.history.back()
    else void navigate({ to: '/config', search: {}, replace: true })
  }

  return <RuntimeSettings focusField={gallery ? undefined : focus} openGallery={openGallery}
    gallery={gallery && <GalleryPage onBack={returnToSettings} />}
    openPlatform={key => void navigate({ to: '/inbox', search: { platformSetting: key } })}
    openEditor={editor => void navigate({ to: editor[2], hash: editor[3] })} />
}
