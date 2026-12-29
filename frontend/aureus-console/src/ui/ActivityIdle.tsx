export function ActivityIdle({ label }: { label: string }) {
  return <div className="ui-activity-idle">
    <span aria-hidden="true">{[0, 1, 2, 3].map(index => <i key={index} className="ui-anim-activity-blink" />)}</span>
    {label}
    <b className="ui-anim-activity-blink" aria-hidden="true" />
  </div>
}
