import { useEffect, useState } from 'react'
import { Button, Checkbox, Drawer, Space, Typography } from 'antd'
import { ArrowDownOutlined, ArrowUpOutlined } from '@ant-design/icons'
import type { SheetMeta } from '../api/types'

export default function ColumnSettings({
  sheet, open, onClose, visible, onChange,
}: {
  sheet: SheetMeta
  open: boolean
  onClose: () => void
  visible: string[]
  onChange: (fields: string[]) => void
}) {
  const [fields, setFields] = useState<string[]>([])
  useEffect(() => setFields(visible), [visible, open])

  const toggle = (field: string, checked: boolean) => {
    setFields((prev) => checked ? [...prev, field] : prev.filter((f) => f !== field))
  }
  const move = (field: string, dir: -1 | 1) => {
    setFields((prev) => {
      const idx = prev.indexOf(field)
      const next = idx + dir
      if (idx < 0 || next < 0 || next >= prev.length) return prev
      const copy = [...prev]
      ;[copy[idx], copy[next]] = [copy[next], copy[idx]]
      return copy
    })
  }
  const groups = Array.from(new Set(sheet.columns.map((c) => c.group)))
  const fieldMap = Object.fromEntries(sheet.columns.map((c) => [c.field, c]))

  return (
    <Drawer
      title="列设置" width={560} open={open} onClose={onClose} destroyOnClose
      extra={<Space>
        <Button onClick={() => setFields(sheet.default_visible)}>恢复默认</Button>
        <Button type="primary" onClick={() => { onChange(fields); onClose() }}>应用</Button>
      </Space>}
    >
      <Typography.Paragraph type="secondary">勾选需要显示的列；在下方调整显示顺序。项目编号/名称建议保留。</Typography.Paragraph>
      <div style={{ maxHeight: '46vh', overflow: 'auto', border: '1px solid #eef1f6', padding: 8, borderRadius: 6 }}>
        {groups.map((g) => (
          <div key={g} style={{ marginBottom: 10 }}>
            <Typography.Text strong>{sheet.columns.find((c) => c.group === g)?.group_label}</Typography.Text>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 2, marginTop: 4 }}>
              {sheet.columns.filter((c) => c.group === g).map((c) => (
                <Checkbox key={c.field} checked={fields.includes(c.field)} onChange={(e) => toggle(c.field, e.target.checked)}>
                  {c.header}
                </Checkbox>
              ))}
            </div>
          </div>
        ))}
      </div>
      <Typography.Title level={5} style={{ marginTop: 14 }}>显示顺序</Typography.Title>
      <div style={{ maxHeight: '26vh', overflow: 'auto', border: '1px solid #eef1f6', borderRadius: 6 }}>
        {fields.map((f, i) => (
          <div key={f} style={{ display: 'flex', alignItems: 'center', padding: '3px 8px', borderBottom: '1px solid #f3f5f9' }}>
            <span style={{ flex: 1, fontSize: 12 }}>{fieldMap[f]?.header || f}</span>
            <Button size="small" type="text" icon={<ArrowUpOutlined />} disabled={i === 0} onClick={() => move(f, -1)} />
            <Button size="small" type="text" icon={<ArrowDownOutlined />} disabled={i === fields.length - 1} onClick={() => move(f, 1)} />
          </div>
        ))}
      </div>
    </Drawer>
  )
}
