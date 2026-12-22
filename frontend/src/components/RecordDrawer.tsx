import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import {
  AutoComplete, Button, DatePicker, Descriptions, Drawer, Form, Input, InputNumber, Modal, Select, Space,
  Spin, Tag, Typography, message, List,
} from 'antd'
import { DeleteOutlined, PlusOutlined } from '@ant-design/icons'
import dayjs from 'dayjs'
import type { ColumnMeta, SheetMeta } from '../api/types'
import { api } from '../api/client'
import FolderOpenButton from './FolderOpenButton'
import { money } from './charts/chartTheme'
import { formatMoney, formatPercent } from '../utils/format'

const SELECT_OPTIONS: Record<string, string[]> = {
  合同状态: ['已签订', '未签订', '已寄出'],
  项目情况: ['正常', '销项'],
  合同是否签订: ['是', '否'],
  合同是否存档: ['是', '否'],
  是否收到委托书: ['是', '否'],
  是否联营: ['是', '否'],
  是否下达委托书: ['是', '否'],
}

const SEARCHABLE_HEADERS = new Set([
  '发包单位', '所属行业', '项目类型', '项目地点', '执行部门', '商务负责人', '项目经理',
])

function SearchableInput({ sheetKey, field, placeholder, value, onChange }: { sheetKey: string; field: string; placeholder?: string; value?: any; onChange?: (v: string) => void }) {
  const [options, setOptions] = useState<{ value: string }[]>([])
  const timer = useRef<number>()
  const load = (kw: string) => {
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => {
      api.distinct(sheetKey, field, kw)
        .then((vals) => setOptions((vals || []).filter(Boolean).map((v) => ({ value: String(v) }))))
        .catch(() => {})
    }, 250)
  }
  return (
    <AutoComplete
      options={options}
      value={value}
      onChange={(v) => onChange?.(v)}
      onSearch={load}
      onFocus={() => load(value || '')}
      filterOption={false}
      allowClear
      placeholder={placeholder}
    />
  )
}

function SectionTitle({ children, count }: { children: ReactNode; count?: number }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 8, margin: '2px 0 10px' }}>
      <span style={{ width: 3, height: 14, background: '#1677ff', borderRadius: 2 }} />
      <Typography.Text strong style={{ fontSize: 13 }}>{children}</Typography.Text>
      {count !== undefined && <Typography.Text type="secondary" style={{ fontSize: 12 }}>共 {count} 条</Typography.Text>}
    </div>
  )
}

function isPercent(col: ColumnMeta) {
  return (col.number_format || '').includes('%')
}

function toFormValues(sheet: SheetMeta, record: any) {
  const values: any = { ...record }
  for (const c of sheet.columns) {
    if (!c.editable) continue
    const v = record?.[c.field]
    if (c.type === 'date' && v) values[c.field] = dayjs(String(v).slice(0, 10))
    if (isPercent(c) && typeof v === 'number') values[c.field] = Math.round(v * 100 * 10000) / 10000
  }
  return values
}

function toPayload(sheet: SheetMeta, values: any) {
  const payload: any = {}
  for (const c of sheet.columns) {
    if (!c.editable) continue
    let v = values[c.field]
    if (v === undefined) continue
    if (c.type === 'date' && v) v = dayjs(v).format('YYYY-MM-DD')
    if (isPercent(c) && typeof v === 'number') v = v / 100
    payload[c.field] = v
  }
  return payload
}

function isFilled(v: any) {
  return v !== undefined && v !== null && !(typeof v === 'string' && !v.trim())
}

function cleanExtras(rows: Record<string, any>[]) {
  const out: Record<string, any>[] = []
  for (const r of rows) {
    const item: Record<string, any> = {}
    for (const [k, v] of Object.entries(r || {})) {
      if (!isFilled(v)) continue
      item[k] = dayjs.isDayjs(v) ? v.format('YYYY-MM-DD') : v
    }
    if (Object.keys(item).length) out.push(item)
  }
  return out
}

function formatValue(col: ColumnMeta, v: any) {
  if (v === null || v === undefined || v === '') return '-'
  if (isPercent(col) && typeof v === 'number') return formatPercent(v)
  if (col.type === 'number' && typeof v === 'number') return formatMoney(v)
  if (col.type === 'year') return String(v)
  return String(v)
}

export default function RecordDrawer({
  sheet, open, mode, recordId, onClose, onSaved, isAdmin,
}: {
  sheet: SheetMeta
  open: boolean
  mode: 'create' | 'edit' | 'detail'
  recordId?: number
  onClose: () => void
  onSaved: () => void
  isAdmin?: boolean
}) {
  const [form] = Form.useForm()
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [record, setRecord] = useState<any>(null)
  const [comments, setComments] = useState<any[]>([])
  const [logs, setLogs] = useState<any[]>([])
  const [extras, setExtras] = useState<Record<string, any>[]>([])

  // === 新明细表 state（project_ledger）===
  const [ledgerRows, setLedgerRows] = useState<any[]>([])
  const [ledgerLoading, setLedgerLoading] = useState(false)
  const [newLedgerType, setNewLedgerType] = useState<'invoice' | 'payment'>('invoice')
  const [newLedgerAmount, setNewLedgerAmount] = useState<number | null>(null)
  const [newLedgerDate, setNewLedgerDate] = useState<any>(null)
  const [newLedgerNote, setNewLedgerNote] = useState('')

  // 已合并进 ledger 明细行的年份字段集合（不再作为独立字段显示）
  const mergedYearFields = useMemo(() => {
    const s = new Set<string>()
    for (const p of sheet.pairs || []) {
      if (p.invoice_year_field) s.add(p.invoice_year_field)
      if (p.payment_year_field) s.add(p.payment_year_field)
    }
    return s
  }, [sheet])

  useEffect(() => {
    if (!open) return
    setRecord(null)
    setComments([])
    setLogs([])
    setExtras([])
    setLedgerRows([])
    setNewLedgerAmount(null)
    setNewLedgerDate(null)
    setNewLedgerNote('')
    if (mode === 'create') {
      form.resetFields()
      return
    }
    if (!recordId) return
    setLoading(true)
    api.record(sheet.key, recordId)
      .then((data) => {
        setRecord(data.record)
        setComments(data.comments || [])
        setLogs(data.logs || [])
        let parsed: any[] = []
        try {
          const raw = data.record?.ledger_extra
          parsed = typeof raw === 'string' ? JSON.parse(raw || '[]') : (Array.isArray(raw) ? raw : [])
        } catch { parsed = [] }
        setExtras(Array.isArray(parsed) ? parsed : [])
        form.setFieldsValue(toFormValues(sheet, data.record))
      })
      .catch((e) => message.error(e.message || '加载失败'))
      .finally(() => setLoading(false))

    // 加载开票回款明细（仅 projects 表）
    if (sheet.key === 'projects') {
      setLedgerLoading(true)
      api.ledgerList(recordId)
        .then((rows) => setLedgerRows(rows || []))
        .catch(() => {})
        .finally(() => setLedgerLoading(false))
    }
  }, [open, mode, recordId, sheet.key])

  const groups = useMemo(() => {
    const map = new Map<string, { label: string; columns: ColumnMeta[] }>()
    // 抽屉中隐藏的字段（纯后台统计用，不做界面展示）
    const hiddenFields = new Set<string>(['c_l'])  // 承接年份：仅后台汇总用
    for (const c of sheet.columns) {
      if (hiddenFields.has(c.field)) continue
      if (mergedYearFields.has(c.field)) continue  // 已合并进 ledger 明细行的年份字段，不再独立显示
      if (mode !== 'detail' && !c.editable) continue
      if (!map.has(c.group)) map.set(c.group, { label: c.group_label, columns: [] })
      map.get(c.group)!.columns.push(c)
    }
    const list = Array.from(map.entries()).map(([key, v]) => ({ key, ...v }))
    // 自定义组顺序：资料路径(archive)放最后；其余按原顺序
    const desiredOrder = ['basic', 'finance', 'output', 'classify', 'other', 'archive']
    list.sort((a, b) => {
      const ai = desiredOrder.indexOf(a.key)
      const bi = desiredOrder.indexOf(b.key)
      return (ai === -1 ? 99 : ai) - (bi === -1 ? 99 : bi)
    })
    return list
  }, [sheet, mode, mergedYearFields])

  const kinds = sheet.ledger?.kinds || []
  const fieldByKind = (p: any, k: any) => (p ? p[`${k.key}_field`] : undefined) as string | undefined
  const watched = Form.useWatch([], form) as any
  // 注意：useWatch([]) 只返回「已注册（已渲染）」字段的值。明细固定列只有在已有记录行渲染后才会注册，
  // 若直接用它判断，会形成死循环：取不到值 → 不渲染行 → 字段不注册 → 永远取不到值。
  // 因此编辑态以 record 为底，再用表单即时值覆盖（用户改动可实时反映，清空后行会自动消失）。
  const currentValues = mode === 'detail'
    ? (record || {})
    : { ...(record || {}), ...(watched || {}) }

  // 统一合并的明细行：固定列的有效值行 + 动态新增行（按笔数 n 连续编号）
  type LedgerRow = {
    n: number                         // 显示的笔数
    source: 'fixed' | 'extra'
    pair?: any                        // 固定列 pair
    extrasIndex?: number              // 动态行下标
    yearValues?: { invoice?: number | null; payment?: number | null }  // 该笔的年份（若有）
  }

  // 载入时的固定明细行快照：只要原来有值就一直显示，
  // 避免用户清空某笔金额后该行消失（消失后字段注销，值又回落到 record 造成「清不掉」）。
  const initialFixedRows = useMemo(() => {
    const s = new Set<number>()
    if (!sheet.ledger) return s
    for (const p of (sheet.pairs || [])) {
      const has = kinds.some((k) => {
        const f = fieldByKind(p, k)
        return f && isFilled(record?.[f])
      })
      if (has) s.add(p.n)
    }
    return s
  }, [sheet, kinds, record])

  const allLedgerRows: LedgerRow[] = useMemo(() => {
    if (!sheet.ledger) return []
    const rows: LedgerRow[] = []
    for (const p of (sheet.pairs || [])) {
      const hasAny = kinds.some((k) => {
        const f = fieldByKind(p, k)
        return f && isFilled(currentValues[f])
      })
      if (hasAny || initialFixedRows.has(p.n)) {
        rows.push({
          n: rows.length + 1,
          source: 'fixed',
          pair: p,
          yearValues: {
            invoice: p.invoice_year_field ? currentValues[p.invoice_year_field] : null,
            payment: p.payment_year_field ? currentValues[p.payment_year_field] : null,
          },
        })
      }
    }
    for (let i = 0; i < extras.length; i++) {
      const r = extras[i]
      rows.push({
        n: rows.length + 1,
        source: 'extra',
        extrasIndex: i,
        yearValues: {
          invoice: isFilled(r.invoice_year) ? r.invoice_year : (isFilled(r.invoice_date) ? Number(String(r.invoice_date).slice(0, 4)) : null),
          payment: isFilled(r.payment_year) ? r.payment_year : (isFilled(r.payment_date) ? Number(String(r.payment_date).slice(0, 4)) : null),
        },
      })
    }
    return rows
  }, [sheet, kinds, currentValues, extras, initialFixedRows])

  const addExtra = () => setExtras((prev) => [...prev, {}])
  const removeExtra = (idx: number) => setExtras((prev) => prev.filter((_, i) => i !== idx))
  const updateExtra = (idx: number, key: string, value: any) => {
    setExtras((prev) => prev.map((r, i) => (i === idx ? { ...r, [key]: value } : r)))
  }

  const submit = async () => {
    try {
      const values = await form.validateFields()
      setSaving(true)
      const payload = toPayload(sheet, values)
      if (sheet.ledger) payload.ledger_extra = cleanExtras(extras)
      if (mode === 'create') {
        await api.create(sheet.key, payload)
        message.success('新增成功')
      } else if (record) {
        await api.update(sheet.key, record.id, { ...payload, version: record.version })
        message.success('保存成功')
      }
      onSaved()
      onClose()
    } catch (e: any) {
      if (e?.errorFields) return
      message.error(e.message || '保存失败')
    } finally {
      setSaving(false)
    }
  }

  const renderField = (c: ColumnMeta) => {
    const opts = SELECT_OPTIONS[c.header]
    const searchable = SEARCHABLE_HEADERS.has(c.header)
    const keyRules = c.field === 'c_a' && sheet.key === 'projects'
      ? {
        validateTrigger: 'onBlur',
        rules: [
          { required: true, whitespace: true, message: `请输入${c.header}` },
          {
            validator: async (_: any, v: string) => {
              const val = (v || '').trim()
              if (!val) return
              const res = await api.valueExists(sheet.key, c.field, val, record?.id)
              if (res.exists) throw new Error(`${c.header}已存在，请更换`)
            },
          },
        ],
      }
      : {}
    return (
      <Form.Item key={c.field} name={c.field} label={c.header} style={{ marginBottom: 10 }} {...keyRules}>
        {searchable ? (
          <SearchableInput sheetKey={sheet.key} field={c.field} placeholder={`输入关键字搜索${c.header}`} />
        ) : opts ? (
          <Select allowClear options={opts.map((v) => ({ value: v, label: v }))} placeholder={c.header} />
        ) : c.type === 'date' ? (
          <DatePicker style={{ width: '100%' }} />
        ) : c.type === 'number' || c.type === 'year' ? (
          <InputNumber
            style={{ width: '100%' }} step={isPercent(c) ? 0.01 : 1}
            addonAfter={isPercent(c) ? '%' : undefined}
          />
        ) : c.field === sheet.folder_field ? (
          <Input placeholder="留空则按“根目录\\年份年项目资料\\编号(8位)␣␣名称”自动生成" />
        ) : c.header.length > 20 ? (
          <Input.TextArea rows={2} />
        ) : (
          <Input />
        )}
      </Form.Item>
    )
  }

  const addLedgerRow = async () => {
    if (!recordId) return
    if (newLedgerAmount === null || newLedgerAmount === undefined) {
      message.warning('请输入金额')
      return
    }
    try {
      await api.ledgerAdd(recordId, {
        type: newLedgerType,
        amount: newLedgerAmount,
        occurred_at: newLedgerDate ? dayjs(newLedgerDate).format('YYYY-MM-DD') : null,
        note: newLedgerNote || null,
      })
      message.success('已添加')
      setNewLedgerAmount(null)
      setNewLedgerDate(null)
      setNewLedgerNote('')
      // 刷新明细列表 + 重算后刷新主表单
      const [rows, rec] = await Promise.all([
        api.ledgerList(recordId),
        api.record(sheet.key, recordId),
      ])
      setLedgerRows(rows || [])
      setRecord(rec.record)
      form.setFieldsValue(toFormValues(sheet, rec.record))
    } catch (e: any) {
      message.error(e.message || '添加失败')
    }
  }

  const deleteLedgerRow = async (lid: number) => {
    if (!recordId) return
    Modal.confirm({
      title: '确认删除这条明细？',
      okText: '删除',
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: async () => {
        try {
          await api.ledgerDelete(lid)
          message.success('已删除')
          const [rows, rec] = await Promise.all([
            api.ledgerList(recordId),
            api.record(sheet.key, recordId),
          ])
          setLedgerRows(rows || [])
          setRecord(rec.record)
          form.setFieldsValue(toFormValues(sheet, rec.record))
        } catch (e: any) {
          message.error(e.message || '删除失败')
        }
      },
    })
  }

  const renderNewLedgerBlock = () => (
    <div style={{
      display: 'flex', gap: 6, alignItems: 'center', marginTop: 8,
      padding: 8, background: '#f6f9ff', borderRadius: 6, flexWrap: 'wrap',
    }}>
      <Select
        size="small" style={{ width: 90 }} value={newLedgerType}
        onChange={setNewLedgerType}
        options={[{ value: 'invoice', label: '开票' }, { value: 'payment', label: '回款' }]}
      />
      <InputNumber
        size="small" style={{ width: 140 }} placeholder="金额"
        value={newLedgerAmount} onChange={(v) => setNewLedgerAmount(v)}
      />
      <DatePicker
        size="small" style={{ width: 140 }} placeholder="日期"
        value={newLedgerDate} onChange={(v) => setNewLedgerDate(v)}
      />
      <Input
        size="small" style={{ width: 140 }} placeholder="备注(可选)"
        value={newLedgerNote} onChange={(e) => setNewLedgerNote(e.target.value)}
      />
      <Button type="primary" size="small" icon={<PlusOutlined />} onClick={addLedgerRow}>
        添加
      </Button>
    </div>
  )

  const renderLedgerPanel = () => {
    if (sheet.key !== 'projects') return null
    if (mode === 'create') return null
    // 汇总统计
    const invTotal = ledgerRows.filter(r => r.type === 'invoice').reduce((s, r) => s + (r.amount || 0), 0)
    const payTotal = ledgerRows.filter(r => r.type === 'payment').reduce((s, r) => s + (r.amount || 0), 0)
    return (
      <div style={{ marginBottom: 14 }}>
        <SectionTitle>开票回款明细</SectionTitle>
        <div style={{ marginBottom: 6, fontSize: 12, color: '#666' }}>
          开票合计：<strong style={{ color: '#1677ff' }}>{formatMoney(invTotal)}</strong> 元
          <span style={{ margin: '0 8px' }}>|</span>
          回款合计：<strong style={{ color: '#52c41a' }}>{formatMoney(payTotal)}</strong> 元
          <span style={{ margin: '0 8px' }}>|</span>
          共 {ledgerRows.length} 条
        </div>
        <Spin spinning={ledgerLoading}>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
            <thead>
              <tr style={{ background: '#eef3fb' }}>
                <th style={thStyle}>#</th>
                <th style={thStyle}>类型</th>
                <th style={{ ...thStyle, textAlign: 'right' }}>金额（元）</th>
                <th style={thStyle}>日期</th>
                <th style={thStyle}>年份</th>
                <th style={thStyle}>备注</th>
                <th style={thStyle}>{mode === 'edit' ? '操作' : ''}</th>
              </tr>
            </thead>
            <tbody>
              {ledgerRows.length === 0 && (
                <tr><td colSpan={7} style={{ ...tdStyle, textAlign: 'center', color: '#999' }}>暂无明细，可在下方添加</td></tr>
              )}
              {ledgerRows.map((r, i) => (
                <tr key={r.id}>
                  <td style={tdStyle}>{i + 1}</td>
                  <td style={tdStyle}>
                    <Tag color={r.type === 'invoice' ? 'blue' : 'green'}>
                      {r.type === 'invoice' ? '开票' : '回款'}
                    </Tag>
                  </td>
                  <td style={{ ...tdStyle, textAlign: 'right' }}>
                    {formatMoney(r.amount)}
                  </td>
                  <td style={tdStyle}>{r.occurred_at || '-'}</td>
                  <td style={tdStyle}>{r.year || '-'}</td>
                  <td style={tdStyle}>{r.note || '-'}</td>
                  <td style={{ ...tdStyle, textAlign: 'center' }}>
                    {mode === 'edit' && (
                      <Button type="text" size="small" danger icon={<DeleteOutlined />}
                        onClick={() => deleteLedgerRow(r.id)} />
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {mode === 'edit' && renderNewLedgerBlock()}
        </Spin>
      </div>
    )
  }

  const thStyle: React.CSSProperties = {
    padding: '6px 8px', border: '1px solid #e8edf5', fontWeight: 600, fontSize: 12,
  }
  const tdStyle: React.CSSProperties = {
    padding: '4px 8px', border: '1px solid #eef1f6', fontSize: 12,
  }

  const renderExtraCell = (kind: any, value: any, onChange: (v: any) => void) => (
    kind.type === 'date' ? (
      <DatePicker
        style={{ width: '100%' }}
        value={value ? (dayjs.isDayjs(value) ? value : dayjs(value)) : null}
        onChange={(v) => onChange(v ? v.format('YYYY-MM-DD') : null)}
      />
    ) : (
      <InputNumber style={{ width: '100%' }} value={value ?? undefined} onChange={(v) => onChange(v)} />
    )
  )

  const renderLedger = () => {
    const invoiceYearPresent = sheet.pairs?.some((p: any) => p.invoice_year_field)
    const paymentYearPresent = sheet.pairs?.some((p: any) => p.payment_year_field)
    // 每笔的 grid：笔数 + kinds.length 个字段 + (可选)两个年份只读 + 删除按钮
    let cols = 1 + kinds.length
    if (invoiceYearPresent) cols += 1
    if (paymentYearPresent) cols += 1
    cols += 1  // 删除按钮
    const grid = `40px repeat(${cols - 2}, 1fr) 32px`
    return (
      <div>
        <Typography.Paragraph type="secondary" style={{ fontSize: 12 }}>
          仅显示已有记录，可按需继续新增；留空不计入汇总，汇总列为系统自动计算。
        </Typography.Paragraph>
        <div style={{ display: 'grid', gridTemplateColumns: grid, gap: 4, fontWeight: 600, fontSize: 12, marginBottom: 6 }}>
          <span>#</span>
          {kinds.map((k) => <span key={k.key}>{k.label}</span>)}
          {invoiceYearPresent && <span style={{ textAlign: 'center' }}>开票年</span>}
          {paymentYearPresent && <span style={{ textAlign: 'center' }}>回款年</span>}
          <span />
        </div>
        {allLedgerRows.map((row) => {
          if (row.source === 'fixed' && row.pair) {
            const p = row.pair
            return (
              <div key={`fixed-${p.n}`} style={{ display: 'grid', gridTemplateColumns: grid, gap: 4, marginBottom: 4, alignItems: 'center' }}>
                <span style={{ lineHeight: '32px', color: '#888', fontSize: 12 }}>{row.n}</span>
                {kinds.map((k) => {
                  const f = fieldByKind(p, k)
                  const col = f ? sheet.columns.find((c) => c.field === f) : undefined
                  return <div key={k.key}>{col ? renderField(col) : null}</div>
                })}
                {invoiceYearPresent && (
                  <Tag style={{ width: '100%', textAlign: 'center', margin: 0, fontSize: 12, color: '#8a6d3b', background: '#fffbe6' }}>
                    {row.yearValues?.invoice ?? '-'}
                  </Tag>
                )}
                {paymentYearPresent && (
                  <Tag style={{ width: '100%', textAlign: 'center', margin: 0, fontSize: 12, color: '#8a6d3b', background: '#fffbe6' }}>
                    {row.yearValues?.payment ?? '-'}
                  </Tag>
                )}
                <span />
              </div>
            )
          } else if (row.source === 'extra' && row.extrasIndex !== undefined) {
            const idx = row.extrasIndex
            return (
              <div key={`extra-${idx}`} style={{ display: 'grid', gridTemplateColumns: grid, gap: 4, marginBottom: 4, alignItems: 'center' }}>
                <span style={{ lineHeight: '32px', color: '#888', fontSize: 12 }}>{row.n}</span>
                {kinds.map((k) => (
                  <div key={k.key}>{renderExtraCell(k, extras[idx]?.[k.key], (v) => updateExtra(idx, k.key, v))}</div>
                ))}
                {invoiceYearPresent && (
                  <Tag style={{ width: '100%', textAlign: 'center', margin: 0, fontSize: 12, color: '#8a6d3b', background: '#fffbe6' }}>
                    {row.yearValues?.invoice ?? '-'}
                  </Tag>
                )}
                {paymentYearPresent && (
                  <Tag style={{ width: '100%', textAlign: 'center', margin: 0, fontSize: 12, color: '#8a6d3b', background: '#fffbe6' }}>
                    {row.yearValues?.payment ?? '-'}
                  </Tag>
                )}
                <Button type="text" danger size="small" icon={<DeleteOutlined />} onClick={() => removeExtra(idx)} />
              </div>
            )
          }
          return null
        })}
        <Button type="dashed" size="small" icon={<PlusOutlined />} onClick={addExtra} style={{ marginTop: 4 }}>
          新增一笔
        </Button>
      </div>
    )
  }

  const renderLedgerDetail = () => {
    const invoiceYearPresent = sheet.pairs?.some((p: any) => p.invoice_year_field)
    const paymentYearPresent = sheet.pairs?.some((p: any) => p.payment_year_field)
    if (!allLedgerRows.length) return <Typography.Text type="secondary" style={{ fontSize: 12 }}>暂无记录</Typography.Text>
    return (
      <table className="ant-table" style={{ width: '100%', borderCollapse: 'collapse' }}>
        <thead>
          <tr>
            <th style={{ padding: 6, background: '#eef3fb', fontSize: 12, border: '1px solid #e8edf5', width: 48 }}>#</th>
            {kinds.map((k) => (
              <th key={k.key} style={{ padding: 6, background: '#eef3fb', fontSize: 12, border: '1px solid #e8edf5' }}>{k.label}</th>
            ))}
            {invoiceYearPresent && <th style={{ padding: 6, background: '#eef3fb', fontSize: 12, border: '1px solid #e8edf5' }}>开票年</th>}
            {paymentYearPresent && <th style={{ padding: 6, background: '#eef3fb', fontSize: 12, border: '1px solid #e8edf5' }}>回款年</th>}
          </tr>
        </thead>
        <tbody>
          {allLedgerRows.map((row, i) => {
            const vals: any = row.source === 'fixed' && row.pair ? record : (row.extrasIndex !== undefined ? extras[row.extrasIndex] : {})
            return (
              <tr key={i}>
                <td style={{ padding: '4px 6px', border: '1px solid #eef1f6', fontSize: 12, textAlign: 'center' }}>{row.n}</td>
                {kinds.map((k) => {
                  const p = row.pair
                  const f = p ? fieldByKind(p, k) : undefined
                  const v = f ? vals?.[f] : vals?.[k.key]
                  const text = k.type === 'number' && typeof v === 'number'
                    ? formatMoney(v)
                    : (isFilled(v) ? String(v) : '-')
                  return <td key={k.key} style={{ padding: '4px 6px', border: '1px solid #eef1f6', fontSize: 12, textAlign: 'right' }}>{text}</td>
                })}
                {invoiceYearPresent && (
                  <td style={{ padding: '4px 6px', border: '1px solid #eef1f6', fontSize: 12, textAlign: 'center', color: '#8a6d3b', background: '#fffbe6' }}>
                    {row.yearValues?.invoice ?? '-'}
                  </td>
                )}
                {paymentYearPresent && (
                  <td style={{ padding: '4px 6px', border: '1px solid #eef1f6', fontSize: 12, textAlign: 'center', color: '#8a6d3b', background: '#fffbe6' }}>
                    {row.yearValues?.payment ?? '-'}
                  </td>
                )}
              </tr>
            )
          })}
        </tbody>
      </table>
    )
  }

  const renderForm = () => (
    <Spin spinning={loading}>
      <Form form={form} layout="vertical" size="small">
        {groups.map((g) => (
          <div key={g.key} style={{ marginBottom: 14 }}>
            <SectionTitle>{g.label}</SectionTitle>
            {g.key === 'ledger' ? renderLedger() : (
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0 14px' }}>
                {g.columns.map(renderField)}
              </div>
            )}
            {g.key === 'finance' && renderLedgerPanel()}
          </div>
        ))}
      </Form>
    </Spin>
  )

  const renderDetail = () => (
    <Spin spinning={loading}>
      {record && (
        <div>
          {groups.map((g) => (
            <div key={g.key} style={{ marginBottom: 16 }}>
              <SectionTitle>{g.label}</SectionTitle>
              {g.key === 'ledger' ? renderLedgerDetail() : (
                <Descriptions bordered size="small" column={2} styles={{ label: { width: 140, fontSize: 12 }, content: { fontSize: 12 } }}>
                  {g.columns.map((c) => (
                    <Descriptions.Item key={c.field} label={c.header}>
                      {formatValue(c, record[c.field])}
                      {!c.editable && <Tag style={{ marginLeft: 6 }} color="gold">公式</Tag>}
                    </Descriptions.Item>
                  ))}
                </Descriptions>
              )}
              {g.key === 'finance' && renderLedgerPanel()}
            </div>
          ))}
          <div style={{ marginBottom: 16 }}>
            <SectionTitle count={comments.length}>批注</SectionTitle>
            {comments.length ? (
              <List size="small" dataSource={comments} renderItem={(c: any) => (
                <List.Item>
                  <List.Item.Meta
                    title={<span><Tag>{c.column_letter} 列</Tag>{c.author || '未知'}</span>}
                    description={<span style={{ whiteSpace: 'pre-wrap' }}>{c.text}</span>}
                  />
                </List.Item>
              )} />
            ) : <Typography.Text type="secondary" style={{ fontSize: 12 }}>暂无批注</Typography.Text>}
          </div>
          <div>
            <SectionTitle count={logs.length}>变更记录</SectionTitle>
            {logs.length ? (
              <List size="small" dataSource={logs} renderItem={(l: any) => {
                let parsed: any = null
                try { parsed = l.detail ? JSON.parse(l.detail) : null } catch { parsed = null }
                const changes = parsed?.changes || {}
                const changeEntries = Object.entries(changes) as [string, { label: string; old: any; new: any }][]
                return (
                  <List.Item>
                    <div style={{ width: '100%' }}>
                      <div style={{ fontSize: 12, color: '#666', marginBottom: 4 }}>
                        <span style={{ fontFamily: 'Consolas, monospace' }}>{l.created_at}</span>
                        {' · '}
                        <span style={{ color: '#1677ff' }}>{l.username}</span>
                        {' · '}
                        <Tag color={l.action === 'DELETE' ? 'red' : l.action === 'CREATE' ? 'green' : 'blue'} style={{ marginRight: 0 }}>
                          {l.action === 'DELETE' ? '删除' : l.action === 'CREATE' ? '新增' : '修改'}
                        </Tag>
                      </div>
                      {changeEntries.length > 0 && (
                        <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12, color: '#333' }}>
                          {changeEntries.map(([field, ch]) => (
                            <li key={field}>
                              <b>{ch.label || field}</b>
                              由 <span style={{ color: '#cf1322' }}>{formatValue({ header: field, type: 'text' } as any, ch.old)}</span>
                              改为 <span style={{ color: '#52c41a' }}>{formatValue({ header: field, type: 'text' } as any, ch.new)}</span>
                            </li>
                          ))}
                        </ul>
                      )}
                      {changeEntries.length === 0 && parsed?.snapshot && (
                        <div style={{ fontSize: 12, color: '#999' }}>记录快照已保存，可在操作日志中追溯</div>
                      )}
                    </div>
                  </List.Item>
                )
              }} />
            ) : <Typography.Text type="secondary" style={{ fontSize: 12 }}>暂无变更记录</Typography.Text>}
          </div>
        </div>
      )}
    </Spin>
  )

  return (
    <Drawer
      title={mode === 'create' ? `新增 - ${sheet.title}` : mode === 'edit' ? `编辑 - ${sheet.title}` : `详情 - ${sheet.title}`}
      width={980} open={open} onClose={onClose} destroyOnClose
      extra={mode !== 'detail' ? (
        <Space>
          <Button onClick={onClose}>取消</Button>
          <Button type="primary" loading={saving} onClick={submit}>保存</Button>
        </Space>
      ) : (
        <Space>
          {sheet.folder && recordId && <FolderOpenButton sheetKey={sheet.key} id={recordId} />}
          <Button type="primary" onClick={() => { onClose() }}>关闭</Button>
        </Space>
      )}
    >
      {mode === 'detail' ? renderDetail() : renderForm()}
    </Drawer>
  )
}
