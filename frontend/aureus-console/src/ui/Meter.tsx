export interface MeterProps {
  label: string
  percent: number | null | undefined
  variant?: 'continuous' | 'battery'
}

export function Meter({ label, percent, variant = 'continuous' }: MeterProps) {
  const value = percent == null ? undefined : Math.max(0, Math.min(100, percent))
  return <div className="ui-meter" data-variant={variant}
    role={value == null ? undefined : 'meter'} aria-label={label} aria-valuenow={value}
    aria-hidden={value == null || undefined} aria-valuemin={0} aria-valuemax={100}>
    <div className="ui-meter-track"><i aria-hidden="true" style={{ transform: `scaleX(${(value ?? 0) / 100})` }} /></div>
  </div>
}
