export const media = {
  drawing: { Forms: 'label span', MediaGrid: 'div span strong' },
  styles: { Forms: './forms.css', MediaGrid: './media-grid.css' },
  layouts: {
    forms: { roots: 'ui-file-selection', children: 'ui-file-picker ui-icon' },
    'media-grid': {
      roots: 'ui-media-browser ui-media-grid ui-media-card ui-media-label ui-media-description ui-media-frame ui-media-pager',
      children: 'ui-btn ui-scroll-edge ui-loading-dots',
    },
  },
}
