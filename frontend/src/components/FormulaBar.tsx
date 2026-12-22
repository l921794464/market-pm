import { LockOutlined } from '@ant-design/icons'
import type { ColumnMeta } from '../api/types'

export default function FormulaBar({
  column, rowNumber, value,
}: {
  column?: ColumnMeta
  rowNumber?: number
  value?: any
}) {
  if (!column) {
    return (
      <div className="formula-bar">
        <div className="formula-name">-</div>
        <div className="formula-value">点击任意单元格查看内容；双击可编辑（公式列只读）</div>
      </div>
    )
  }
  const display = column.editable
    ? value === null || value === undefined || value === '' ? '' : String(value)
    : (column.formula_proto || '').replace(/\b([A-Z]{1,3})2\b/g, `$1${rowNumber || 2}`)
  return (
    <div className="formula-bar">
      <div className="formula-name">{column.letter}{rowNumber}</div>
      <div className={`formula-value ${column.editable ? '' : 'derived'}`}>
        {!column.editable && <LockOutlined style={{ marginRight: 6 }} />}
        {display || (value != null ? String(value) : '')}
        {!column.editable && <span style={{ marginLeft: 10, color: '#8a6d3b' }}>公式列（只读）</span>}
      </div>
    </div>
  )
}
