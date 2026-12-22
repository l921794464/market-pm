import { useEffect, useState } from 'react'
import { Button, Drawer, Input, InputNumber, Select, Space, DatePicker, Divider, Empty } from 'antd'
import { DeleteOutlined, PlusOutlined } from '@ant-design/icons'
import dayjs from 'dayjs'
import type { ColumnMeta, Filter, SheetMeta } from '../api/types'

const OPS = [
  { value: 'eq', label: '等于' },
  { value: 'ne', label: '不等于' },
  { value: 'contains', label: '包含' },
  { value: 'in', label: '属于（多个）' },
  { value: 'gte', label: '大于等于' },
  { value: 'lte', label: '小于等于' },
  { value: 'between', label: '区间' },
  { value: 'empty', label: '为空' },
  { value: 'not_empty', label: '不为空' },
]

interface Row {
  id: number
  key?: string
  op: string
  value?: any
  value2?: any
}

export default function FilterBuilder({
  sheet, open, onClose, value, onApply,
}: {
  sheet: SheetMeta
  open: boolean
  onClose: () => void
  value: Filter[]
  onApply: (filters: Filter[]) => void
}) {
  const [rows, setRows] = useState<Row[]>([])
  const fieldMap = Object.fromEntries(sheet.columns.map((c) => [c.field, c]))

  useEffect(() => {
    if (!open) return
    setRows(value.map((f, i) => ({
      id: Date.now() + i, key: f.key, op: f.op,
      value: Array.isArray(f.value) ? f.value[0] : f.value,
      value2: Array.isArray(f.value) ? f.value[1] : undefined,
    })))
  }, [open])

  const add = () => setRows((r) => [...r, { id: Date.now(), op: 'eq' }])
  const remove = (id: number) => setRows((r) => r.filter((x) => x.id !== id))
  const patch = (id: number, p: Partial<Row>) => setRows((r) => r.map((x) => (x.id === id ? { ...x, ...p } : x)))

  const apply = () => {
    const filters: Filter[] = []
    for (const r of rows) {
      if (!r.key) continue
      const col = fieldMap[r.key]
      if (!col) continue
      if (['empty', 'not_empty'].includes(r.op)) {
        filters.push({ key: r.key, op: r.op })
        continue
      }
      if (r.op === 'between') {
        if (r.value === undefined || r.value2 === undefined) continue
        filters.push({ key: r.key, op: r.op, value: [r.value, r.value2] })
        continue
      }
      if (r.value === undefined || r.value === null || r.value === '') continue
      if (r.op === 'in') {
        const arr = String(r.value).split(/[,，;；]/).map((s) => s.trim()).filter(Boolean)
        filters.push({ key: r.key, op: 'in', value: arr })
      } else {
        filters.push({ key: r.key, op: r.op, value: r.value })
      }
    }
    onApply(filters)
    onClose()
  }

  const renderValue = (r: Row, col: ColumnMeta, second = false) => {
    const val = second ? r.value2 : r.value
    const setVal = (v: any) => patch(r.id, second ? { value2: v } : { value: v })
    if (col.type === 'date') {
      return <DatePicker style={{ width: 160 }} value={val ? dayjs(val) : null} onChange={(d) => setVal(d ? d.format('YYYY-MM-DD') : undefined)} />
    }
    if (col.type === 'number' || col.type === 'year') {
      return <InputNumber style={{ width: 160 }} value={val} onChange={(v) => setVal(v)} placeholder={col.header} />
    }
    return <Input style={{ width: 200 }} value={val} onChange={(e) => setVal(e.target.value)} placeholder={col.header} />
  }

  return (
    <Drawer title="高级筛选" width={620} open={open} onClose={onClose} destroyOnClose
      extra={<Space><Button onClick={() => setRows([])}>清空</Button><Button type="primary" onClick={apply}>应用筛选</Button></Space>}>
      <Space direction="vertical" style={{ width: '100%' }} size={12}>
        {rows.length === 0 && <Empty description="暂无筛选条件，点击下方按钮添加" />}
        {rows.map((r) => {
          const col = r.key ? fieldMap[r.key] : undefined
          const noValue = ['empty', 'not_empty'].includes(r.op)
          return (
            <Space key={r.id} wrap align="start">
              <Select
                style={{ width: 200 }} showSearch placeholder="选择列" value={r.key}
                onChange={(v) => patch(r.id, { key: v, value: undefined, value2: undefined })}
                options={sheet.columns.map((c) => ({
                  value: c.field,
                  label: <span>{c.header}{!c.editable && <span style={{ color: '#aaa' }}>（公式）</span>}</span>,
                }))}
                filterOption={(input, option) => String(option?.label ?? '').includes(input)}
              />
              <Select style={{ width: 120 }} value={r.op} onChange={(v) => patch(r.id, { op: v })} options={OPS} />
              {col && !noValue && r.op !== 'between' && renderValue(r, col)}
              {col && r.op === 'between' && (
                <Space>
                  {renderValue(r, col)}
                  <span>至</span>
                  {renderValue(r, col, true)}
                </Space>
              )}
              <Button icon={<DeleteOutlined />} onClick={() => remove(r.id)} />
            </Space>
          )
        })}
        <Divider style={{ margin: '4px 0' }} />
        <Button type="dashed" icon={<PlusOutlined />} onClick={add} block>添加条件</Button>
      </Space>
    </Drawer>
  )
}
