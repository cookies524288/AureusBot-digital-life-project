(() => {
  const findings = []
  const tolerance = 2 // CSS pixels for rounding and font overhang
  const describe = element => {
    const names = Array.from(element.classList).filter(name => /^(ui-|shell-|console-|cfg-)/.test(name))
    const index = Array.from(element.parentElement?.children ?? []).indexOf(element) + 1
    return [element.localName, ...names.slice(0, 2)].join('.') + ':nth-child(' + index + ')'
  }
  const bounds = box => [box.x, box.y, box.width, box.height].map(Math.round)
  const report = (rule, element, severity, evidence) => {
    const parent = element.parentElement
    findings.push({
      rule, severity,
      target: parent ? describe(parent) + ' > ' + describe(element) : element.localName,
      evidence: { rect: bounds(element.getBoundingClientRect()), ...evidence }
    })
  }
  const doc = document.documentElement
  const width = doc.clientWidth
  const height = doc.clientHeight
  if (doc.scrollWidth > width + tolerance) {
    report('page-overflow', doc, 'error', { excess: doc.scrollWidth - width })
  }
  const outside = box => box.left < -tolerance || box.right > width + tolerance ||
    box.top < -tolerance || box.bottom > height + tolerance
  const picker = '.ui-picker[data-variant=select] .ui-picker-panel'
  const overlays = 'dialog[open], :popover-open, [role=menu], [role=listbox], [role=tooltip], ' + picker
  const controls = 'button, a[href], input, textarea, select, [role=button], [role=switch], [role=tab]'
  const root = Array.from(document.querySelectorAll(':modal')).at(-1) ?? document.body
  const visible = element => element.checkVisibility({ opacityProperty: true, visibilityProperty: true })
  const cuts = mode => mode === 'hidden' || mode === 'clip'
  const scrolls = mode => mode === 'auto' || mode === 'scroll'
  // Chromium serializes each layer as color, four lengths and optional inset.
  // Only a hard, visible lower edge belongs to the raised button's silhouette.
  const buttonDepth = shadow => {
    let depth = 0
    for (const layer of shadow.split(/,\s*(?=[a-z])/)) {
      if (layer.includes('inset') || /(?:rgba\([^)]*,|\/)\s*0\)/.test(layer)) continue
      const edge = layer.match(/ ([\d.]+)px 0px (-?[\d.]+)px$/)
      if (edge && Number(edge[1]) > 0) depth = Math.max(depth, Number(edge[1]) + Number(edge[2]))
    }
    return depth
  }
  // A scrollable parent can reveal a clipped control on that axis. A plain
  // overflow:hidden parent cannot. Stop at fixed and top-layer boundaries.
  const checkClip = (element, box, kind, depth = 0) => {
    let checkX = kind !== 'shadow', checkY = kind !== 'shadow'
    let travel = 0
    for (let child = element; child.parentElement && (checkX || checkY || depth); child = child.parentElement) {
      if (child === root || child.matches(':popover-open') || getComputedStyle(child).position === 'fixed') break
      const parent = child.parentElement
      const { overflowX, overflowY, textOverflow, webkitLineClamp, clipPath } = getComputedStyle(parent)
      if (clipPath === 'inset(50%)') return
      if (kind === 'text' && (textOverflow === 'ellipsis' || webkitLineClamp !== 'none')) return
      if (overflowX === 'visible' && overflowY === 'visible') continue
      const rect = parent.getBoundingClientRect()
      const dx = Math.max(rect.left - box.left, box.right - rect.right, 0)
      const dy = Math.max(rect.top - box.top, box.bottom - rect.bottom, 0)
      if ((checkX && cuts(overflowX) && dx > tolerance) || (checkY && cuts(overflowY) && dy > tolerance)) {
        report(kind + '-clipped', element, 'review', {
          ancestor: describe(parent), excess: [Math.round(dx), Math.round(dy)]
        })
        return
      }
      if (depth && overflowY !== 'visible') {
        // Inner scroll ranges can move the button up inside an outer clip.
        if (scrolls(overflowY)) travel += Math.max(0, parent.scrollHeight - parent.clientHeight - parent.scrollTop)
        const top = rect.top + parent.clientTop
        const bottom = top + parent.clientHeight
        // clientHeight rounds to an integer. Skip edges outside the current view.
        if (box.bottom <= top || box.bottom > bottom + .5) depth = 0
        const room = bottom - box.bottom + travel
        if (depth && room + .5 < depth) {
          report('button-shadow-clipped', element, 'review', {
            ancestor: describe(parent), depth, excess: Math.round(depth - room)
          })
          return
        }
      }
      if (scrolls(overflowX) && parent.scrollWidth > parent.clientWidth) checkX = false
      if (scrolls(overflowY) && parent.scrollHeight > parent.clientHeight) checkY = false
    }
    if (checkX && (box.left < -tolerance || box.right > width + tolerance)) {
      report(kind + '-bounds', element, 'review', { width, content: bounds(box) })
    }
  }
  for (const overlay of document.querySelectorAll(overlays)) {
    if (overlay.matches('[role=listbox]') && overlay.closest(picker)) continue
    const box = overlay.getBoundingClientRect()
    if (visible(overlay) && outside(box)) {
      report('overlay-bounds', overlay, overlay.matches(':modal') ? 'error' : 'review', { width, height })
    }
  }
  const active = []
  for (const element of root.querySelectorAll('*')) {
    if (!(element instanceof HTMLElement) || element.closest('[inert]') || !visible(element)) continue
    const box = element.getBoundingClientRect()
    const style = getComputedStyle(element)
    if (style.clipPath === 'inset(50%)') continue
    if (box.width <= tolerance || box.height <= tolerance) {
      // A collapsed grid track can make an entire scrollable editor unreachable.
      if (box.width > tolerance && scrolls(style.overflowY) && element.scrollHeight > tolerance &&
          element.querySelector(controls) && !element.closest('[aria-hidden=true]')) {
        report('collapsed-scroll-region', element, 'error', { contentHeight: element.scrollHeight })
      }
      continue
    }
    const control = element.matches(controls)
    // Chromium exposes the rendered selection's width on a closed base-select.
    // Longer unselected options belong to the popup and do not count.
    if (element instanceof HTMLSelectElement && box.bottom > 0 && box.top < height &&
        !element.multiple && element.size <= 1 &&
        element.selectedIndex >= 0 && !element.matches(':open') && style.textOverflow !== 'ellipsis' &&
        element.scrollWidth > element.clientWidth + tolerance) {
      report('select-overflow', element, 'review', { dx: element.scrollWidth - element.clientWidth })
    }
    if (!element.matches('input, textarea, select, option, script, style') &&
        style.textOverflow !== 'ellipsis' && style.webkitLineClamp === 'none') {
      const words = Array.from(element.childNodes).filter(node => node.nodeType === Node.TEXT_NODE && node.data.trim())
      const dx = element.scrollWidth - element.clientWidth
      const dy = element.scrollHeight - element.clientHeight
      if (words.length && element.clientWidth && element.clientHeight &&
          ((dx > tolerance && (cuts(style.overflowX) || control && style.overflowX === 'visible')) ||
           (dy > tolerance && (cuts(style.overflowY) || control && style.overflowY === 'visible')))) {
        report('text-overflow', element, 'review', { dx, dy })
      } else if (!control && !element.closest(controls) && !scrolls(style.overflowX) && !scrolls(style.overflowY)) {
        for (const node of words) {
          const range = document.createRange()
          range.selectNodeContents(node)
          const textBox = range.getBoundingClientRect()
          if (textBox.width && textBox.height) checkClip(element, textBox, 'text')
        }
      }
    }
    if (!control) continue
    const raised = element.matches('.ui-btn') && box.bottom > 0 && box.bottom <= height &&
      box.right > 0 && box.left < width
    const depth = raised ? buttonDepth(style.boxShadow) : 0
    if (style.pointerEvents === 'none' || element.matches(':disabled')) {
      if (depth) checkClip(element, box, 'shadow', depth)
      continue
    }
    checkClip(element, box, 'control', depth)
    const x = box.x + box.width / 2
    const y = box.y + box.height / 2
    if (x < 0 || y < 0 || x >= width || y >= height) continue
    const covering = document.elementFromPoint(x, y)
    if (covering && !element.contains(covering)) {
      // A scroll edge or an open menu intentionally hides the surface beneath it.
      if (covering.closest(overlays) !== element.closest(overlays)) continue
      if (document.elementsFromPoint(x, y).includes(element) &&
          [0.2, 0.8].every(f => !element.contains(document.elementFromPoint(box.x + box.width * f, y)))) {
        report('covered-control', element, 'review', { covering: describe(covering) })
      }
      continue
    }
    for (const other of active) {
      if (other.element.contains(element) || other.element.closest(overlays) !== element.closest(overlays)) continue
      const dx = Math.min(box.right, other.box.right) - Math.max(box.left, other.box.left)
      const dy = Math.min(box.bottom, other.box.bottom) - Math.max(box.top, other.box.top)
      if (dx > tolerance && dy > tolerance) {
        // Only flag painted intersections. The full bounding box of a row
        // scrolled under a footer may cross it without any shared hit area.
        const stack = document.elementsFromPoint(
          Math.max(box.left, other.box.left) + dx / 2,
          Math.max(box.top, other.box.top) + dy / 2
        )
        if (!stack.includes(element) || !stack.includes(other.element)) continue
        report('control-overlap', element, 'review', {
          other: describe(other.element), otherRect: bounds(other.box), overlap: [Math.round(dx), Math.round(dy)]
        })
      }
    }
    active.push({ element, box })
  }
  return findings
})()
