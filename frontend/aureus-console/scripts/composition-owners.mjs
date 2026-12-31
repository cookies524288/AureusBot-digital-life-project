import { entry } from './composition-entry.mjs'
import { dashboard } from './composition-dashboard.mjs'
import { inbox } from './composition-inbox.mjs'
import { streams } from './composition-streams.mjs'
import { editing } from './composition-editing.mjs'
import { management } from './composition-management.mjs'
import { resources } from './composition-resources.mjs'

import { memory } from './composition-memory.mjs'
import { learning } from './composition-learning.mjs'
import { media } from './composition-media.mjs'

// Grants are exact. A file in ui/ cannot draw simply because it lives beside an owner.
const shared = {
  drawing: {
    Badge: 'span', Button: 'button a span', ButtonGroup: 'div', Card: 'div', ConfirmDialog: 'div',
    Dialog: 'dialog div h2 form fieldset p', Disclosure: 'details summary div', Divider: 'hr', Drawer: '',
    Controls: 'label input div span', Composites: 'header h2 h3 h4 dl dt dd div p strong span',
    Feedback: 'div span', NoticeCard: 'div span strong',
    ActivityList: 'ul li span time', ActivityIdle: 'div span i b', Meter: 'div i',
    Tile: 'span div path g',
    Templates: 'section div h1 span main form a', SettingsLayout: 'div aside form label span nav fieldset legend h3 section code',
    EmptyState: 'div p', Field: 'div label', FieldHelp: 'div b', FilePicker: 'input', FormRow: 'div label span',
    Grid: 'div', Inline: 'div', Input: 'input', ListRow: 'ul li', NavItem: 'a', NoticeSurface: 'div',
    Markdown: 'div p h4 h5 h6 strong em del br hr blockquote code pre ol ul li span a table thead tr th tbody td',
    PageFrame: 'div', PageHeader: 'header div h1 p', Pager: 'button span form nav', Panel: 'div',
    Progress: 'progress div span', ScrollEdge: 'div', SearchField: 'span', Section: 'section', Select: 'span select option optgroup div',
    Stack: 'div', Switch: 'label input span', Tabs: 'div span button nav h2', Textarea: 'textarea',
    'icons/Icon': 'svg path img span', 'icons/marks': 'svg circle image path g',
  },
  styles: {
    Markdown: './markdown.css',
    NoticeCard: './notices.css', Templates: './templates.css', SettingsLayout: './settings-layout.css',
    FieldHelp: './settings-layout.css',
  },
  templates: {
    Templates: ['ResourcePage', 'SettingsPage', 'DashboardPage', 'ConversationPage', 'TaskPage'],
  },
  layouts: {
    markdown: { roots: 'ui-markdown' },
    notices: {
      roots: `
        notice-card notice-copy notice-actions notice-info notice-sr-only notice-progress notice-count
        toast-host notice-stack notice-group notice-wait
      `,
      children: 'error ok leaving btn ui-btn',
    },
    templates: {
      selectors: ['[data-surface-frame]:has(> .ui-template-task)'],
      roots: `
        ui-template ui-template-task ui-template-feedback ui-template-stream ui-resource-list ui-resource-heading ui-resource-feedback
        ui-directory ui-directory-panes ui-directory-list ui-directory-detail ui-fixed-toolbar ui-toolbar-body ui-floating-composer
        ui-task-frame ui-task-form ui-workbench ui-workbench-header ui-workbench-feedback
      `,
      children: 'ui-page-header ui-page-header-main ui-page-header-actions ui-directory-back ui-thread-heading ui-card ui-previews ui-grid ui-btn ui-input ui-region-feedback ui-feedback-text ui-feedback-trigger ui-scroll-edge ui-tabs ui-tab-panel ui-sr-only ui-tab-list ui-nav-item ui-loading-dots ui-pager ui-pager-info',
    },
    'settings-layout': {
      roots: 'full-config-settings cfg-layout config-head-actions full-config-workarea config-detail-stack ui-field-tip ui-field-help',
      children: `
        full-config-head-row config-draft-status config-toolbar config-feedback config-sidebar cfg-search ui-search-field
        cfg-search-state cfg-search-results nav-item cfg-tab-column cfg-tabs count cfg-path cfg-detail-card cfg-detail-column cfg-details
        cfg-section-head cfg-section-body ui-inline ui-btn ui-switch ui-stack ui-setting-row ui-setting-label ui-setting-control ui-select-wrap
      `,
      selectors: ["[data-theme='dark'] .cfg-layout"],
    },
  },
}

export const owners = new Map()
export const styleEntries = new Map([['src/main.tsx', './styles.css']])
export const templates = new Map()
export const layouts = new Map()

function register(map, name, value) {
  if (map.has(name)) throw new Error(`重复登记组件或样式所有者 ${name}`)
  map.set(name, value)
}

const words = list => list.trim().split(/\s+/).filter(Boolean)
for (const group of [shared, entry, resources, editing, management, dashboard, inbox, streams, memory, learning, media]) {
  for (const [name, tags] of Object.entries(group.drawing)) register(owners, `src/ui/${name}.tsx`, new Set(words(tags)))
  for (const [name, style] of Object.entries(group.styles ?? {})) register(styleEntries, `src/ui/${name}.tsx`, style)
  for (const [name, list] of Object.entries(group.templates ?? {})) register(templates, `src/ui/${name}.tsx`, list)
  for (const [name, { roots, children = '', selectors = [] }] of Object.entries(group.layouts ?? {})) {
    // A reference to a child control never authorizes restyling it globally.
    register(layouts, `src/ui/${name}.css`, {
      roots: new Set(words(roots)), classes: new Set([...words(roots), ...words(children)]), selectors: new Set(selectors),
    })
  }
}
