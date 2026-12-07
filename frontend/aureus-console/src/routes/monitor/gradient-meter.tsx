import './gradient-meter.css'

export function GradientMeter({ label, percent, role = 'progressbar' }: {
  label: string; percent: number; role?: 'meter' | 'progressbar'
}) {
  return <div className="monitor-meter" role={role} aria-label={label} aria-valuenow={percent}
    aria-valuemin={0} aria-valuemax={100}>
    <i aria-hidden="true" style={{ width: `${percent}%` }} />
  </div>
}
