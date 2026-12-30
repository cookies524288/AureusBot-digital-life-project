export const inbox = {
  drawing: {
    ThreadLayout: 'div nav section span header h2 h3 i strong',
    Media: 'span img figure div p',
    Shortcuts: 'div button',
  },
  styles: { ThreadLayout: './threads.css', Media: './media.css', Shortcuts: './shortcuts.css' },
  layouts: {
    threads: {
      roots: `ui-threads ui-thread-list ui-thread-pane ui-thread-entry ui-thread-open ui-thread-copy ui-thread-preview
        ui-thread-details ui-thread-title ui-thread-heading ui-thread-back ui-thread-score
        ui-thread-activity ui-thread-status ui-thread-actions`,
      children: 'ui-scroll-edge ui-btn ui-btn-icon ui-feedback-text ui-icon ui-fixed-toolbar ui-toolbar-body ui-region-feedback',
    },
    media: {
      roots: 'ui-avatar ui-media ui-media-thumbnail ui-media-caption ui-media-canvas',
      children: 'ui-btn',
    },
    shortcuts: { roots: 'ui-shortcuts ui-desktop-icon', children: 'ui-icon' },
  },
}
