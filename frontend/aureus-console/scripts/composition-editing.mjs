export const editing = {
  drawing: {
    Editing: 'form fieldset legend label div code',
  },
  styles: { Editing: './editing.css' },
  layouts: {
    editing: {
      selectors: ['.ui-stack > .ui-setting-row:not(:first-child)'],
      roots: 'ui-edit-form ui-search-form ui-field-group ui-option-row ui-setting-row ui-setting-label ui-setting-control ui-edit-code',
      children: 'ui-btn ui-field-label ui-field-description ui-switch ui-input ui-select ui-textarea ui-inline ui-search-field ui-select-wrap',
    },
  },
}
