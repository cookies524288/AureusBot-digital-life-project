export const management = {
  drawing: {
    FlowBoard: 'div span svg defs marker path strong p ul li',
    Management: 'div span small section h3 ol li pre',
    PixelSlider: 'div input span',
  },
  styles: { FlowBoard: './flow-board.css', Management: './management.css', PixelSlider: './pixel-slider.css' },
  layouts: {
    'pixel-slider': { roots: 'ui-pixel-slider' },
    'flow-board': {
      roots: 'ui-flow-board ui-flow-header ui-flow-key ui-flow-stage ui-flow-wires ui-flow-node ui-flow-status ui-flow-help ui-flow-routes',
      children: 'ui-tile ui-disclosure',
      selectors: [
        "[data-theme='dark'] .ui-flow-board:not([data-ui-preview-theme='light'] *)",
        "[data-ui-preview-theme='dark'] .ui-flow-board",
      ],
    },
    management: {
      roots: 'ui-directory-editor ui-editor-columns ui-editor-sidebar ui-editor-entries ui-directory-choice ui-ordered-list ui-source-block',
      children: 'ui-icon ui-input ui-select ui-select-wrap ui-search-field',
    },
  },
}
