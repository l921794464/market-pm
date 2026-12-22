import { useEffect, useMemo, useRef, useState } from 'react'
import { Button, DatePicker, Input, InputNumber, Space, Table, Tooltip } from 'antd'
import { DeleteOutlined, EditOutlined, EyeOutlined, LockOutlined } from '@ant-design/icons'
import { Resizable } from 'react-resizable'
import dayjs from 'dayjs'
import type { ColumnMeta, SheetMeta } from '../api/types'
import { formatMoney, formatPercent, formatInt } from '../utils/format'
import FolderOpenButton from './FolderOpenButton'

const ResizableTitle = (props: any) => {
  const { onResize, width, ...restProps } = props
  if (!width) return <th {...restProps} />
  return (
    <Resizable
      width={width} height={0}
      handle={<span className="react-resizable-handle" onClick={(e) => e.stopPropagation()} />}
      onResize={onResize}
      draggableOpts={{ enableUserSelectHack: false }}
    >
      <th {...restProps} />
    </Resizable>
  )
}

function isPercent(c: ColumnMeta) {
  return (c.number_format || '').includes('%')
}

function formatCell(c: ColumnMeta, v: any) {
  if (v === null || v === undefined || v === '') return ''
  if (isPercent(c) && typeof v === 'number') return formatPercent(v)
  if (c.type === 'number' && typeof v === 'number') return formatMoney(v)
  if (c.type === 'year' && typeof v === 'number') return formatInt(v)
  return String(v)
}

function SortIcon({ active, direction }: { active: boolean; direction: 'asc' | 'desc' }) {
  const color = active ? '#1677ff' : '#bfbfbf'
  const size = 7
  if (direction === 'asc') {
    return <svg width={size} height={size} viewBox="0 0 10 6" style={{ marginLeft: 3, display: 'inline-block' }}><polygon points="5,0 10,6 0,6" fill={color} /></svg>
  }
  return <svg width={size} height={size} viewBox="0 0 10 6" style={{ marginLeft: 3, display: 'inline-block' }}><polygon points="0,0 10,0 5,6" fill={color} /></svg>
}

interface Props {
  sheet: SheetMeta
  rows: any[]
  loading: boolean
  total: number
  page: number
  pageSize: number
  sort?: string
  order: 'asc' | 'desc' | undefined
  visibleFields: string[]
  selectedRowKeys: React.Key[]
  selectedCell: { recordId: number; field: string; rowNumber: number; value: any } | null
  isAdmin?: boolean
  highlightFields?: string[]
  disableInlineEdit?: boolean
  noPagination?: boolean
  onPageChange: (page: number, pageSize: number) => void
  onSortChange: (field: string | undefined, order: 'asc' | 'desc' | undefined) => void
  onSelectCell: (cell: any) => void
  onSelectionChange: (keys: React.Key[]) => void
  onView: (row: any) => void
  onEdit: (row: any) => void
  onDelete: (row: any) => void
  onInlineSave: (row: any, field: string, value: any) => Promise<void>
}

export default function WorkbookGrid(props: Props) {
  const {
    sheet, rows, loading, total, page, pageSize, sort, order, visibleFields,
    selectedRowKeys, selectedCell, isAdmin, highlightFields = [], disableInlineEdit = false,
    noPagination = false,
    onPageChange, onSortChange,
    onSelectCell, onSelectionChange, onView, onEdit, onDelete, onInlineSave,
  } = props
  const [editing, setEditing] = useState<{ id: number; field: string; value: any } | null>(null)
  const [widths, setWidths] = useState<Record<string, number>>({})
  const wrapperRef = useRef<HTMLDivElement>(null)
  const [gridHeight, setGridHeight] = useState(400)

  useEffect(() => {
    const el = wrapperRef.current
    if (!el) return
    // 真实测量：scroll.y 只是 antd Table 的 body 区域高度，不含表头。
    // 正确公式：bodyHeight = wrapperHeight - 表头实际高度 - 分页条（如有）- 底部内边距
    const update = () => {
      // 真实读取 antd 渲染出的表头 DOM 高度（size="small" 一般 39px）
      const headerEl = el.querySelector('.ant-table-header') as HTMLElement | null
      const headerH = headerEl?.offsetHeight || 39
      // 分页条实际高度（pagination=false 时为 0）
      const paginationEl = el.querySelector('.ant-pagination') as HTMLElement | null
      const paginationH = paginationEl?.offsetHeight || 0
      const bottomPad = 6 // 底部留一点呼吸空间
      const bodyH = el.clientHeight - headerH - paginationH - bottomPad
      setGridHeight(Math.max(120, bodyH))
    }
    update()
    // 等 antd Table 渲染完表头后再测一次
    const raf = requestAnimationFrame(update)
    const ro = new ResizeObserver(update)
    ro.observe(el)
    return () => { cancelAnimationFrame(raf); ro.disconnect() }
  }, [noPagination, rows.length])

  useEffect(() => {
    setWidths({})
    setEditing(null)
  }, [sheet.key])

  const fieldMap = useMemo(() => Object.fromEntries(sheet.columns.map((c) => [c.field, c])), [sheet])

  const columns: any[] = useMemo(() => {
    const cols: any[] = [
      {
        title: '#', key: '__row', width: 54, fixed: 'left', align: 'center',
        render: (_: any, __: any, i: number) => (
          <span style={{ color: '#98a2b3', fontSize: 11 }}>{(page - 1) * pageSize + i + 1}</span>
        ),
      },
    ]
    for (const field of visibleFields) {
      const c = fieldMap[field]
      if (!c) continue
      const width = widths[c.field] || Math.min(260, Math.max(80, c.width * 7))
      const isActive = sort === c.field
      cols.push({
        key: c.field,
        dataIndex: c.field,
        title: (
          <span style={{ cursor: 'pointer', userSelect: 'none', display: 'inline-flex', alignItems: 'center', lineHeight: 1.4 }}
            onClick={(e) => {
              e.stopPropagation()
              // 三态循环：同一列 asc→desc→取消→asc；不同列直接 asc
              if (isActive) {
                if (order === undefined) onSortChange(c.field, 'asc')
                else if (order === 'asc') onSortChange(c.field, 'desc')
                else onSortChange(undefined, undefined)
              } else {
                onSortChange(c.field, 'asc')
              }
            }}
          >
            {c.header}
            {!c.editable && <LockOutlined style={{ marginLeft: 4, color: '#b58b2a', fontSize: 10 }} />}
            <span style={{ marginLeft: 4, display: 'inline-flex', flexDirection: 'column', gap: 0, lineHeight: 1, verticalAlign: 'middle' }}>
              <SortIcon active={isActive && order === 'asc'} direction="asc" />
              <SortIcon active={isActive && order === 'desc'} direction="desc" />
            </span>
          </span>
        ),
        width,
        fixed: [sheet.key_field, sheet.name_field].includes(c.field) ? 'left' : undefined,
        ellipsis: true,
        className: c.editable ? 'editable-cell' : 'grid-derived-cell',
        render: (v: any, row: any) => {
          if (editing && editing.id === row.id && editing.field === c.field) {
            const commit = async (val: any) => {
              setEditing(null)
              if (val !== v) await onInlineSave(row, c.field, val)
            }
            if (c.type === 'date') {
              return <DatePicker
                autoFocus size="small" open
                defaultValue={v ? dayjs(String(v).slice(0, 10)) : undefined}
                onChange={(d) => commit(d ? d.format('YYYY-MM-DD') : null)}
                onBlur={() => setEditing(null)}
              />
            }
            if (c.type === 'number' || c.type === 'year') {
              return <InputNumber
                autoFocus size="small" style={{ width: '100%' }}
                defaultValue={v == null ? undefined : Number(v)}
                onChange={(val) => setEditing((e) => e ? { ...e, value: val } : e)}
                onPressEnter={(e: any) => commit(e.currentTarget.value === '' ? null : Number(e.currentTarget.value))}
                onBlur={(e: any) => commit(e.target.value === '' ? null : Number(e.target.value))}
              />
            }
            return <Input
              autoFocus size="small"
              defaultValue={v == null ? '' : String(v)}
              onChange={(e) => setEditing((x) => x ? { ...x, value: e.target.value } : x)}
              onPressEnter={(e: any) => commit(e.currentTarget.value)}
              onBlur={(e: any) => commit(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Escape') setEditing(null) }}
            />
          }
          const negative = (c.type === 'number' && typeof v === 'number' && v < 0)
          return (
            <span
              title={formatCell(c, v)}
              style={{
                color: !c.editable ? '#7a5d1f' : negative ? '#cf1322' : undefined,
                fontVariantNumeric: 'tabular-nums',
              }}
            >
              {formatCell(c, v)}
            </span>
          )
        },
        onCell: (row: any) => {
          const isHighlight = highlightFields.includes(c.field) && typeof row[c.field] === 'number' && row[c.field] > 0
          const classes = [
            selectedCell?.recordId === row.id && selectedCell?.field === c.field ? 'grid-selected' : '',
            isHighlight ? 'cell-highlight-pink' : '',
          ].filter(Boolean).join(' ')
          return {
            onClick: () => onSelectCell({
              recordId: row.id, field: c.field, value: row[c.field],
              rowNumber: rows.findIndex((r) => r.id === row.id) + 1 + (page - 1) * pageSize + 1,
            }),
            onDoubleClick: () => {
              if (disableInlineEdit) return // 承接项目总表：禁用双击编辑，仅通过编辑按钮入口
              if (c.editable) setEditing({ id: row.id, field: c.field, value: row[c.field] })
            },
            className: classes || undefined,
          }
        },
      })
    }
    cols.push({
      title: '操作', key: '__action', width: sheet.folder ? 190 : 130, fixed: 'right',
      render: (_: any, row: any) => (
        <Space size={0}>
          <Tooltip title="查看详情"><Button size="small" type="text" icon={<EyeOutlined />} onClick={() => onView(row)} /></Tooltip>
          <Tooltip title="编辑"><Button size="small" type="text" icon={<EditOutlined />} onClick={() => onEdit(row)} /></Tooltip>
          {sheet.folder && <FolderOpenButton sheetKey={sheet.key} id={row.id} />}
          {isAdmin && (
            <Tooltip title="删除（仅管理员）"><Button size="small" type="text" danger icon={<DeleteOutlined />} onClick={() => onDelete(row)} /></Tooltip>
          )}
        </Space>
      ),
    })
    return cols
  }, [sheet, fieldMap, visibleFields, rows, page, pageSize, sort, order, widths, editing, selectedCell, isAdmin])

  const totalWidth = columns.reduce((s, c) => s + (c.width || 120), 0)

  return (
    <div ref={wrapperRef} className="workbook-grid">
    <Table
      rowKey="id"
      size="small"
      bordered
      loading={loading}
      columns={columns}
      dataSource={rows}
      components={{ header: { cell: ResizableTitle } }}
      scroll={{ x: totalWidth, y: gridHeight }}
      virtual
      pagination={noPagination ? false : {
        current: page,
        pageSize,
        total,
        showSizeChanger: true,
        pageSizeOptions: ['100', '200', '500'],
        showTotal: (t) => `共 ${t.toLocaleString()} 条`,
        onChange: onPageChange,
        onShowSizeChange: onPageChange,
        style: { padding: '6px 8px', marginBottom: 0 },
      }}
      rowSelection={{
        selectedRowKeys,
        onChange: onSelectionChange,
        columnWidth: 36,
        fixed: true,
      }}
      onChange={() => { /* 排序已由表头 title 内点击自行处理 */ }}
      onRow={() => ({})}
      locale={{ emptyText: '暂无数据' }}
    />
    </div>
  )
}
