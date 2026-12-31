export const dashboard = {
  drawing: {
    PackedBoard: 'div',
    Dashboard: 'article div span strong nav',
    StatusEmitter: 'svg defs path g use',
    Terminal: 'section header h2 div ol li span pre',
  },
  styles: { Dashboard: './dashboard.css', Terminal: './terminal.css', PackedBoard: './packed-board.css', StatusEmitter: './emitter.css' },
  layouts: {
    'packed-board': { roots: 'ui-packed ui-packed-grid' },
    dashboard: {
      roots: 'ui-dashboard-actions ui-dashboard-tile ui-dashboard-links ui-dashboard-title ui-dashboard-card ui-dashboard-body ui-readout ui-signal ui-bounded-feed',
      children: 'shell-icon ui-tile ui-card-heading ui-region-feedback ui-text ui-loading-dots ui-scroll-edge',
      selectors: ['[data-surface-frame]:has(> .ui-dashboard-card)', "[data-theme='dark'] .ui-dashboard-tile", "[data-ui-preview-theme='dark'] .ui-dashboard-tile"],
    },
    terminal: {
      roots: 'ui-terminal ui-terminal-bar ui-terminal-tabs ui-terminal-layer ui-terminal-name ui-terminal-actions ui-terminal-screen ui-terminal-time',
      children: 'ui-btn ui-region-feedback ui-disclosure-summary',
    },
    emitter: { roots: 'ui-emitter ui-idle-arc ui-thought-stars ui-thought-star ui-unknown-arc' },
  },
}
