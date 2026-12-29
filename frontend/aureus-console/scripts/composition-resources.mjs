export const resources = {
  drawing: {
    DataTable: 'div table thead tr th tbody td span label',
    Picker: 'div strong small',
  },
  styles: { DataTable: './data-table.css', Picker: './picker.css' },
  layouts: {
    'data-table': { roots: 'ui-table', children: 'ui-badge ui-btn ui-btn-icon ui-icon' },
    picker: { roots: 'ui-picker', children: 'ui-btn ui-picker-panel ui-input ui-icon' },
  },
}
