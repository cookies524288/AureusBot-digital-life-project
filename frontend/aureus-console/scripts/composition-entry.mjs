// The shell and gallery draw previews. Their consumers can only compose public slots.
export const entry = {
  drawing: {
    AppShell: 'div nav main span',
    WindowBar: 'header div',
    'gallery/DesignGallery': 'div ul nav strong li code span svg path h2',
  },
  styles: {
    'gallery/DesignGallery': './gallery.css',
  },
  layouts: {
    'gallery/gallery': {
      selectors: ['.console-route:has(> .ui-template > .ui-gallery)'],
      roots: `
        ui-gallery ui-gallery-head ui-gallery-preview ui-gallery-grid ui-gallery-group
        ui-layout-sample ui-gallery-inset ui-gallery-icons ui-gallery-stage ui-gallery-press
        ui-gallery-dot ui-gallery-wire ui-gallery-nav ui-gallery-index
        ui-gallery-tools ui-gallery-summary ui-gallery-playback ui-gallery-route ui-gallery-field ui-gallery-variants
      `,
      children: `
        ui-tabs ui-tab-list ui-tab-panel ui-form-row ui-field-label ui-divider ui-field ui-select-wrap
        ui-switch ui-input ui-textarea ui-select ui-icon ui-btn ui-tab ui-stack toast-host notice-stack
      `,
    },
    shell: {
      roots: `
        desktop-titlebar desktop-drag desktop-back console-skip console-layout console-nav console-main
        console-route-viewport console-route
        shell-backdrop shell-brand shell-brand-link shell-mark shell-icon shell-item shell-label
        shell-group shell-scroll shell-foot ui-task-frame
      `,
      children: 'ui-icon ui-btn ui-page-frame',
      selectors: [
        'html:has(#root > .desktop-titlebar)', '#root > .desktop-titlebar .desktop-drag',
        "[data-theme='dark'] .shell-mark", "[data-theme='dark'] .console-nav :is(.shell-item,.shell-group)",
        '.console-route.ui-page-frame[data-layout-width]',
        ".console-route:not([data-layout-bleed='true'])",
        ":where(.console-main) .ui-btn:where(:not(.ui-btn-ghost, :disabled, [aria-disabled='true']))",
        ':where(.console-layout *)', '.console-layout .scrollbar-edge::-webkit-scrollbar-thumb',
      ],
    },
  },
}
