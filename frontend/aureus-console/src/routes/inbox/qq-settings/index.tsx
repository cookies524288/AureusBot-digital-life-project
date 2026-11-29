import RuntimeSettings from '../../config/settings'

export default function QQSettings({ onBack }: { onBack: () => void }) {
  return <RuntimeSettings onBack={onBack} />
}
