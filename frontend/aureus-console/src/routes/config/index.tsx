import { useNavigate, useSearch } from '@tanstack/react-router'
import RuntimeSettings from './settings'

export default function ConfigPage() {
  const navigate = useNavigate()
  const focus = useSearch({ strict: false, select: search => search.focus })
  return <RuntimeSettings focusField={focus}
    openPlatform={key => void navigate({ to: '/inbox', search: { platformSetting: key } })}
    openEditor={editor => void navigate({ to: editor[2], hash: editor[3] })} />
}
