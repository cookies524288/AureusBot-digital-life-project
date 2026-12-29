import RuntimeSettings from '../../config/settings'

export default function QQSettings({ onBack, focusField }: { onBack: () => void; focusField?: string }) {
  return <RuntimeSettings onBack={onBack} focusField={focusField} />
}
