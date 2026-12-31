import { readFileSync } from 'node:fs'
import { relative } from 'node:path'
import postcss from 'postcss'
import { layouts } from './composition-owners.mjs'

// These are the drawing owners. New files do not become owners by moving under ui/.
const controls = 'src/ui/ui.css'
const motion = 'src/ui/motion/motion.css'
const variables = new Set(['src/ui/tokens.css', 'src/ui/surfaces.css'])
const entry = 'src/styles.css'
const controlClasses = new Set(`
  ui-badge ui-btn ui-btn-danger ui-btn-ghost ui-btn-icon ui-btn-primary ui-btn-sm ui-button-group
  ui-card ui-dialog ui-dialog-actions ui-dialog-body ui-dialog-head ui-disclosure ui-disclosure-summary ui-disclosure-content ui-divider
  ui-drawer ui-empty ui-empty-action ui-empty-desc ui-empty-icon ui-empty-title ui-field
  ui-field-description ui-field-error ui-field-label ui-file-picker ui-form-row ui-form-row-control
  ui-grid ui-header-stitch ui-icon ui-inline ui-input ui-list-row ui-nav-item ui-notice-surface
  ui-page-frame ui-page-header ui-page-header-actions ui-page-header-main ui-page-header-subtitle
  ui-pager ui-pager-info ui-pager-jump ui-panel ui-picker-panel ui-progress ui-status-strip ui-scroll-edge
  ui-search-field ui-search-icon ui-section ui-select ui-select-sm ui-select-wrap ui-sr-only
  ui-stack ui-switch ui-switch-track ui-tab ui-tab-indicator ui-tabs-header ui-tab-list ui-textarea
  ui-checkbox ui-asset-pick ui-asset-check ui-selectable ui-filter-bar ui-card-heading ui-facts ui-action-row ui-summary ui-text ui-form-dialog
  ui-loading-dots ui-region-feedback ui-feedback-text ui-feedback-detail ui-feedback-trigger ui-receipt-action ui-receipt-slot
  ui-metrics ui-outcome ui-outcome-title ui-outcome-context
  ui-stage-row ui-stage-label ui-stage-status ui-stage-duration ui-stage-cursor ui-stage-reason
  ui-tile ui-flow-edge ui-meter ui-meter-track ui-activity-idle ui-activity-list ui-record-list ui-tab-panel
`.trim().split(/\s+/))
const motionClasses = new Set(`
  notice-card notice-progress notice-wait
  ui-ordered-list ui-pixel-slider ui-desktop-icon
  console-nav console-route shell-backdrop shell-brand shell-brand-link shell-group shell-item shell-label
  ui-anim-activity-blink ui-anim-activity-dots ui-anim-ambient-orbit ui-anim-dialog-enter
  ui-anim-drawer-enter ui-anim-flow-dash ui-anim-item-enter ui-anim-nav-expand ui-anim-overview
  ui-anim-reveal ui-anim-shimmer-text ui-anim-status-pulse ui-anim-tab-switch
  ui-disclosure-popup
`.trim().split(/\s+/))
const motionSelectors = /^(?::root|\[data-motion-(?:[\w-]+='[\w-]+'|composer)\](?::focus-within)?|dialog(?:\[data-drawer\])?\[open\](?:\[data-closing='true'\])?(?:::backdrop)?|details\[open\] > :not\(summary\))$/
const tokenSelectors = /^(?::root(?:\[data-(?:font|theme)='[\w-]+'\])?|\[data-(?:ui-preview-theme|density)(?:='[\w-]+')?\])$/
const baseImports = new Set([...variables, controls, motion, 'src/ui/shell.css'].map(path => path.replace(/^src\//, './')))
const baseSelectors = new Set([
  '*, *::before, *::after', 'html', 'body', ":root[data-font='system'] body",
  ':is(button, input, select, textarea)', ':is(code, pre, kbd, samp)', 'a', ':focus-visible',
  ':is(h1, h2, h3, h4, h5, h6, button, summary)', ':is(h1, h2, h3, h4, h5, h6)',
  'h1', 'h2', 'h3', 'button, summary', 'button:disabled',
])

function normalized(value) {
  return value.replace(/\r\n?/g, '\n').trim()
}

function symbol(node) {
  const parts = []
  for (let current = node; current && current.type !== 'root'; current = current.parent) {
    if (current.type === 'rule') parts.unshift(normalized(current.selector))
    if (current.type === 'atrule') parts.unshift('@' + current.name + ' ' + normalized(current.params))
  }
  return parts.join(' > ') || '<stylesheet>'
}

function ownsRule(file, rule) {
  if (variables.has(file)) return rule.selectors.every(part => tokenSelectors.test(part))
  const layout = layouts.get(file)
  if (layout) return rule.selectors.every(part => {
    if (layout.selectors.has(part)) return true
    if (!part.startsWith('.') || /[\\#]|\[class\b/.test(part)) return false
    const classes = [...part.matchAll(/\.([-\w]+)/g)]
    return classes.length && layout.roots.has(classes[0][1]) && classes.every(([, name]) => layout.classes.has(name))
  })
  if (file === controls || file === motion) {
    return rule.selectors.every(part => {
      if (file === motion && rule.parent.name === 'keyframes') return /^(?:from|to|[\d.]+%)$/.test(part)
      if (file === motion && motionSelectors.test(part)) return true
      if (file === motion && part === '.notice-card.leaving') return true
      if (file === controls && /^(?:\[data-surface-frame\]|dialog::backdrop|\[data-layout-width='(?:standard|wide|full)'\])$/.test(part)) return true
      if (!/^(?:\.|:(?:is|where)\(|dialog\.|details:not\()/.test(part) || /[\\#]|\[class\b/.test(part)) return false
      const classes = [...part.matchAll(/\.([-\w]+)/g)]
      return classes.length && classes.every(([, name]) => controlClasses.has(name) || file === motion && motionClasses.has(name))
    })
  }
  return file === entry && rule.parent.type === 'root' && baseSelectors.has(rule.selector)
}

function ownsAtRule(file, node) {
  switch (node.name.toLowerCase()) {
    case 'import':
      return file === entry && baseImports.has(node.params.replace(/^(['"])(.*?)\1$/, '$2'))
    case 'property':
      return file === 'src/ui/shell.css' && node.params === '--page-shadow-gutter'
    case 'font-face':
      return file === 'src/ui/tokens.css'
    case 'media':
    case 'supports':
    case 'container':
      return true
    default:
      return file === motion && /^(?:-\w+-)?keyframes$/i.test(node.name)
  }
}

export function inspectStyles(root, styles, record) {
  for (const path of new Set(styles)) {
    const file = relative(root, path).replaceAll('\\', '/')
    const source = postcss.parse(readFileSync(path, 'utf8'), { from: path })
    function report(node, rule, owner, replacement) {
      record({ file, line: node.source.start.line, symbol: symbol(node), rule, owner, replacement })
    }
    source.walk(node => {
      if (node.type === 'comment') return
      if (node.type === 'decl') {
        if (file !== motion && /^(?:-\w+-)?(?:animation|transition|view-transition)(?:-|$)/i.test(node.prop)) {
          report(node, 'no-private-motion', 'src/ui/motion/', '使用组件的交互状态和动效预设。')
        }
        if (node.parent.type === 'root') {
          report(node, 'no-page-css', 'src/ui/', '由共享控件或模板定义样式。')
        }
        return
      }
      if (node.type === 'rule' && ownsRule(file, node)) return
      if (node.type === 'atrule' && ownsAtRule(file, node)) return
      const privateSelector = node.type === 'rule' && /\.ui-[\w-]+/.test(node.selector)
      report(node, privateSelector ? 'no-private-selector' : 'no-page-css',
        'src/ui/', privateSelector ? '请使用公共控件属性。' : '将布局和绘制交给共享组件或页面模板。')
    })
  }
}
