import { useId, type Key, type ReactNode } from 'react'
import { useListUpdates } from './motion/updates'
import './data-table.css'

export interface DataColumn<Row> {
  label: string
  cell: (row: Row, id: string) => ReactNode
  kind?: 'name' | 'number' | 'control' | 'actions'
}

export interface DataTableProps<Row> {
  label: string
  columns: readonly DataColumn<Row>[]
  rows: readonly Row[]
  rowKey: (row: Row) => Key
  empty?: ReactNode
  detail?: (row: Row) => ReactNode
}

/** Reflow the same cells at narrow widths. No second set of controls or detail state. */
export function DataTable<Row>({ label, columns, rows, rowKey, detail, empty }: DataTableProps<Row>) {
  const id = useId()
  const table = useListUpdates<HTMLTableElement>()
  return <div className="ui-table">
    <table ref={table} aria-label={label}>
      <thead><tr>{columns.map(column =>
        <th scope="col" data-kind={column.kind} key={column.label}>{column.label}</th>)}</tr></thead>
      {!rows.length && empty && <tbody><tr><td colSpan={columns.length}>{empty}</td></tr></tbody>}
      {rows.map((row, index) => {
        const expanded = detail?.(row)
        return <tbody key={rowKey(row)}>
          <tr>{columns.map((column, position) => {
            const control = `${id}-${index}-${position}`
            return <td key={column.label} data-kind={column.kind}>
              {column.kind === 'control'
                ? <label htmlFor={control}>{column.label}</label>
                : <span aria-hidden="true">{column.label}</span>}
              {column.cell(row, control)}
            </td>
          })}</tr>
          {expanded && <tr><td colSpan={columns.length}>{expanded}</td></tr>}
        </tbody>
      })}
    </table>
  </div>
}
