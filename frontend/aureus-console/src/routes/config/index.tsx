import { useSearch } from '@tanstack/react-router'
import RuntimeSettings from './settings'

export default function ConfigPage() {
  const focus = useSearch({ strict: false, select: search => search.focus })
  return <RuntimeSettings focusField={focus} />
}
