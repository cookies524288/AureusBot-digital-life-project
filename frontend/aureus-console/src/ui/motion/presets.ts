export const MOTION_SLOTS = {
  'route-enter': ['blur-reveal', 'slide-up', 'fade', 'instant'],
  'dialog-enter': ['blur-scale', 'pop', 'fade', 'instant'],
  'drawer-enter': ['blur-slide', 'slide', 'fade', 'instant'],
  press: ['tactile-3d', 'flat', 'none'],
  notice: ['fade-progress', 'slide-progress', 'instant'],
  'status-pulse': ['ring-ping', 'soft-breath', 'none'],
  'activity-blink': ['pixel-step', 'smooth-fade', 'none'],
  'flow-dash': ['march', 'slow-march', 'none'],
  'ambient-orbit': ['star-wave', 'calm', 'none'],
  'nav-expand': ['bezier-reveal', 'snappy', 'instant'],
  'card-hover': ['lift', 'none'],
  'tab-switch': ['reveal', 'instant'],
  'control-feedback': ['responsive', 'instant'],
  'item-enter': ['rise', 'fade', 'instant'],
} as const

export type MotionSlot = keyof typeof MOTION_SLOTS
export type MotionPreset<K extends MotionSlot> = (typeof MOTION_SLOTS)[K][number]
export type MotionPresetMap = { [K in MotionSlot]?: MotionPreset<K> }

export const MOTION_SLOT_NAMES = Object.keys(MOTION_SLOTS) as MotionSlot[]
export const DEFAULT_MOTION_PRESETS = Object.fromEntries(
  MOTION_SLOT_NAMES.map(slot => [slot, MOTION_SLOTS[slot][0]]),
) as { [K in MotionSlot]: (typeof MOTION_SLOTS)[K][0] }

export function motionPresetAttributes<K extends MotionSlot>(slot: K, preset: MotionPreset<K>) {
  return { [`data-motion-${slot}`]: preset }
}

export function currentMotionPreset<K extends MotionSlot>(slot: K): MotionPreset<K> {
  const name = Object.keys(motionPresetAttributes(slot, DEFAULT_MOTION_PRESETS[slot]))[0]
  const value = globalThis.document?.documentElement.getAttribute(name)
  const choices: readonly string[] = MOTION_SLOTS[slot]
  return value && choices.includes(value) ? value as MotionPreset<K> : DEFAULT_MOTION_PRESETS[slot]
}

const subscribers = new Map<MotionSlot, Set<() => void>>()

/** Finish imperative effects only when their own effective preset changes. */
export function watchMotionPreset(slot: MotionSlot, stop: () => void) {
  const listeners = subscribers.get(slot) ?? new Set()
  subscribers.set(slot, listeners)
  listeners.add(stop)
  return () => { listeners.delete(stop) }
}

/** 未提供或无效的预设使用内置默认值，避免从上个材质包残留。 */
export function applyMotionPresets(presets: MotionPresetMap): void {
  const root = document.documentElement
  for (const slot of MOTION_SLOT_NAMES) {
    const candidate = presets[slot]
    const allowed: readonly string[] = MOTION_SLOTS[slot]
    const value = candidate && allowed.includes(candidate) ? candidate : DEFAULT_MOTION_PRESETS[slot]
    const changed = value !== currentMotionPreset(slot)
    for (const [name, preset] of Object.entries(motionPresetAttributes(slot, value))) root.setAttribute(name, preset)
    if (changed) for (const stop of Array.from(subscribers.get(slot) ?? [])) stop()
  }
}

export function resetMotionPresets(): void {
  applyMotionPresets({})
}
