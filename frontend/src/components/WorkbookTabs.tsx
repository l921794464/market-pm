import { Tag } from 'antd'
import type { SheetMeta } from '../api/types'

export default function WorkbookTabs({
  sheets, active, counts, onChange,
}: {
  sheets: SheetMeta[]
  active: string
  counts: Record<string, number>
  onChange: (key: string) => void
}) {
  return (
    <div className="sheet-tabs">
      {sheets.map((s) => (
        <div key={s.key} className={`sheet-tab ${active === s.key ? 'active' : ''}`} onClick={() => onChange(s.key)}>
          <span>{s.title}</span>
          {!s.editable && <Tag color="default" style={{ marginInlineEnd: 0, fontSize: 10, lineHeight: '16px' }}>只读</Tag>}
          {counts[s.key] !== undefined && <span className="count">({counts[s.key]})</span>}
        </div>
      ))}
    </div>
  )
}
