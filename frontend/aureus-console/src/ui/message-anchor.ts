type AnchorKind = 'message' | 'record'
const keys = { message: 'data-message-key', record: 'data-record-id' } as const

export interface MessageAnchor {
  key: string
  offset: number
}

/** Rectangles use viewport coordinates. Scroll offsets are local CSS pixels, including under CSS zoom. */
function localOffset(area: HTMLElement, bounds: DOMRect, row: HTMLElement) {
  return (row.getBoundingClientRect().top - bounds.top) / (area.currentCSSZoom ?? 1)
}

export function captureMessageAnchor(area: HTMLElement, kind: AnchorKind = 'message'): MessageAnchor | undefined {
  const bounds = area.getBoundingClientRect()
  if (!bounds.height) return
  const rows = area.querySelectorAll<HTMLElement>('[' + keys[kind] + ']')
  let start = 0
  let end = rows.length
  while (start < end) {
    const middle = (start + end) >>> 1
    if (rows[middle].getBoundingClientRect().bottom <= bounds.top) start = middle + 1
    else end = middle
  }
  const row = rows[start]
  const key = row?.getAttribute(keys[kind])
  if (key) return { key, offset: localOffset(area, bounds, row) }
}

export function restoreMessageAnchor(area: HTMLElement, anchor?: MessageAnchor, kind: AnchorKind = 'message'): boolean {
  if (!anchor) return false
  const row = area.querySelector<HTMLElement>('[' + keys[kind] + '="' + CSS.escape(anchor.key) + '"]')
  const bounds = area.getBoundingClientRect()
  if (!row || !bounds.height) return false
  const delta = localOffset(area, bounds, row) - anchor.offset
  if (delta) area.scrollTo({ top: area.scrollTop + delta, behavior: 'instant' })
  return true
}
