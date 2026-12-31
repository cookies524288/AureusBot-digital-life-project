export const learning = {
  drawing: {
    PreviewCard: 'span div strong',
    Collection: 'div nav span strong small',
    AssetGrid: 'div figure span',
  },
  styles: { PreviewCard: './preview-card.css', Collection: './collection.css', AssetGrid: './asset-grid.css' },
  layouts: {
    'preview-card': {
      roots: 'ui-previews ui-preview-card ui-preview-open ui-preview-heading ui-preview-name ui-preview-mark ui-preview-copy ui-preview-details ui-preview-progress ui-preview-body ui-preview-footer',
      children: 'ui-resource-list ui-icon',
    },
    collection: {
      roots: 'ui-collection ui-collection-content ui-collection-sidebar ui-collection-list ui-collection-option ui-collection-copy ui-collection-count ui-collection-fields ui-collection-feedback',
      children: 'ui-field ui-select-wrap ui-search-field ui-select ui-input ui-region-feedback ui-scroll-edge',
    },
    'asset-grid': {
      roots: `ui-asset-workspace ui-asset-toolbar ui-asset-controls ui-asset-status ui-asset-batch ui-asset-grid
        ui-asset-card ui-asset-frame ui-asset-open ui-asset-info ui-asset-title ui-asset-meta ui-asset-counts ui-asset-tags
        ui-asset-actions ui-asset-original ui-asset-preview`,
      children: 'ui-search-field ui-inline ui-badge ui-pager ui-loading-dots',
    },
  },
}
