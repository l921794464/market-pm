import { useEffect, useMemo, useState } from 'react'
import {
  Button, Checkbox, DatePicker, Empty, Input, Modal, Select, Space, Spin, Tag, Typography, message,
} from 'antd'
import {
  DeleteOutlined, PlusOutlined, ReloadOutlined, FilterOutlined,
} from '@ant-design/icons'
import { useNavigate } from 'react-router-dom'
import type { Filter, MetaResponse, SheetMeta } from '../api/types'
import { api } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import WorkbookGrid from '../components/WorkbookGrid'
import SheetStatusBar from '../components/SheetStatusBar'
import FilterBuilder from '../components/FilterBuilder'
import RecordDrawer from '../components/RecordDrawer'

let metaCache: MetaResponse | null = null

// 承接项目总表（projects）专属默认显示列（按需求固定）
const PROJECTS_DEFAULT_COLUMNS = [
  'c_a', // 项目编号
  'c_d', // 项目名称
  'c_e', // 发包单位
  'c_f', // 合同状态
  'c_j', // 预算金额
  'c_k', // 合同额
  'c_n', // 总开票金额
  'c_o', // 总回款金额
  'c_p', // 总尾款金额
  'c_r', // 开票未回款金额
]

// 单元格高亮：值 > 0 的浅粉色
const HIGHLIGHT_FIELDS = ['c_p', 'c_r']

type YearScope = 'current' | '3y' | '5y' | 'all'

// 承接项目总表（projects）顶部快捷筛选项配置
// 保留：项目承接年份（顶部 yearScope 选择器）、合同状态
// 移除：执行部门 c_bz、发包单位 c_e
// 新增：合同额 c_k、总开票金额 c_n、项目总回款 c_o、总尾款金额 c_p、开票未回款金额 c_r（金额直接数字匹配）
// 新增：合同签订时间 c_g（区间月份）、项目类型 c_bx
const PROJECTS_NUMBER_FILTERS = [
  { key: 'c_k', label: '合同额' },
  { key: 'c_n', label: '总开票金额' },
  { key: 'c_o', label: '项目总回款' },
  { key: 'c_p', label: '总尾款金额' },
  { key: 'c_r', label: '开票未回款金额' },
]

function yearScopeFilter(scope: YearScope): Filter[] {
  const current = new Date().getFullYear()
  if (scope === '3y') return [{ key: 'c_l', op: 'gte', value: current - 2 }]
  if (scope === '5y') return [{ key: 'c_l', op: 'gte', value: current - 4 }]
  if (scope === 'all') return []
  return [{ key: 'c_l', op: 'eq', value: current }]
}

export default function WorkbookPage({ sheetKey }: { sheetKey: string }) {
  const { user } = useAuth()
  const navigate = useNavigate()
  const [meta, setMeta] = useState<MetaResponse | null>(metaCache)

  useEffect(() => {
    if (metaCache) return
    api.meta().then((m) => { metaCache = m; setMeta(m) }).catch((e) => message.error(e.message))
  }, [])

  const sheet = meta?.sheets.find((s) => s.key === sheetKey)

  if (!meta || !sheet) return <div style={{ padding: 80, textAlign: 'center' }}><Spin size="large" /></div>

  return (
    <div className="workbook">
      <DataSheet key={sheet.key} sheet={sheet} meta={meta} isAdmin={user?.role === 'admin'}
        onChanged={() => {}} />
    </div>
  )
}

function DataSheet({ sheet, meta, isAdmin, onChanged }: { sheet: SheetMeta; meta: MetaResponse; isAdmin: boolean; onChanged: () => void }) {
  const navigate = useNavigate()
  const isProjects = sheet.key === 'projects'
  const storageKey = `mps_cols_${isProjects ? 'projects_default' : sheet.key}`
  const [visibleFields, setVisibleFields] = useState<string[]>(() => {
    if (isProjects) return [...PROJECTS_DEFAULT_COLUMNS]
    try {
      const raw = localStorage.getItem(storageKey)
      if (raw) return JSON.parse(raw)
    } catch { /* ignore */ }
    return sheet.default_visible
  })
  const [rows, setRows] = useState<any[]>([])
  const [total, setTotal] = useState(0)
  const [aggregates, setAggregates] = useState<Record<string, number>>({})
  const [loading, setLoading] = useState(false)
  const [page, setPage] = useState(1)
  // projects 表：无分页，一次性拉全部（后端上限 5000）；fb 表保留分页
  const [pageSize, setPageSize] = useState(isProjects ? 5000 : 100)
  const [sort, setSort] = useState<string | undefined>(isProjects ? 'c_a' : undefined)
  const [order, setOrder] = useState<'asc' | 'desc' | undefined>(isProjects ? 'desc' : undefined)
  const [keyword, setKeyword] = useState('')
  const [keywordInput, setKeywordInput] = useState('')
  const [accumKeywords, setAccumKeywords] = useState<string[]>([])
  const [accumMode, setAccumMode] = useState(false)
  const [quick, setQuick] = useState<Record<string, any>>({})
  const [advanced, setAdvanced] = useState<Filter[]>([])
  const [options, setOptions] = useState<Record<string, any[]>>({})
  const [selectedRowKeys, setSelectedRowKeys] = useState<React.Key[]>([])
  const [selectedCell, setSelectedCell] = useState<any>(null)
  const [filterOpen, setFilterOpen] = useState(false)
  const [drawer, setDrawer] = useState<{ mode: 'create' | 'edit' | 'detail'; id?: number }>({ mode: 'create' })
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [yearScope, setYearScope] = useState<YearScope>('current')
  // projects 表专属：金额快捷筛选（直接精确匹配数字）
  const [numberFilters, setNumberFilters] = useState<Record<string, string>>({})
  // projects 表专属：合同签订时间月份区间（[start, end] 或 null）
  const [signMonthRange, setSignMonthRange] = useState<[any, any] | null>(null)

  // 默认筛选条件列：projects 用需求指定的字段，fb 保留原行为
  // projects 顶部快捷选择器：只保留【合同状态 c_f】+【项目类型 c_bx】
  // （原"执行部门 c_bz"和"发包单位 c_e"已移除）
  const quickFilterFields = useMemo(() => {
    if (isProjects) {
      return sheet.dimensions.filter((d) => ['c_f', 'c_bx'].includes(d.field))
    }
    return sheet.dimensions.slice(0, 5)
  }, [sheet, isProjects])

  useEffect(() => {
    if (!isProjects) return
    // projects 默认年份筛选：当年
    setYearScope('current')
  }, [isProjects, sheet.key])

  useEffect(() => {
    setPage(1)
  }, [keyword, quick, advanced, yearScope, numberFilters, signMonthRange])

  // 搜索逻辑（修正版）：
  // - 非叠加模式：输入框内容实时作为关键词（debounce 300ms）；清空输入框 = 清空搜索
  // - 叠加模式：仅在用户按回车/点击搜索按钮（onSearch）时，才把当前输入框内容加入累加列表
  //   并清空输入框；已累加的关键词由标签 chips 上的 ✕ 单独删除，清空输入框不影响已累加结果
  useEffect(() => {
    if (accumMode) return // 叠加模式下，实时输入不影响 keyword，等 onSearch 提交
    const t = setTimeout(() => {
      setKeyword(keywordInput.trim())
    }, 300)
    return () => clearTimeout(t)
  }, [keywordInput, accumMode])

  const submitKeyword = () => {
    const kw = keywordInput.trim()
    if (!kw) return
    if (accumMode) {
      // 叠加：去重新增，然后清空输入框（已累加的保留在 accumKeywords）
      setAccumKeywords((prev) => (prev.includes(kw) ? prev : [...prev, kw]))
      setKeywordInput('')
    } else {
      // 非叠加：直接作为当前搜索词
      setKeyword(kw)
    }
  }

  // 把累加关键词合并成最终 keyword 字符串（后端按空格拆分多关键词 OR）
  useEffect(() => {
    if (!accumMode) return // 非叠加模式由 keywordInput 直接驱动 keyword
    setKeyword(accumKeywords.join(' '))
  }, [accumKeywords, accumMode])

  // 切换叠加模式时的清理：取消勾选 → 清空累加列表，恢复成输入框实时搜索
  useEffect(() => {
    if (!accumMode) {
      setAccumKeywords([])
      setKeyword(keywordInput.trim())
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [accumMode])

  useEffect(() => {
    const dims = sheet.dimensions || []
    Promise.all(dims.map((d) => api.distinct(sheet.key, d.field).then((v) => [d.field, v] as const).catch(() => [d.field, []] as const)))
      .then((pairs) => setOptions(Object.fromEntries(pairs)))
  }, [sheet.key])

  const filters = useMemo<Filter[]>(() => {
    const out: Filter[] = []
    for (const [k, v] of Object.entries(quick)) {
      if (v !== undefined && v !== null && v !== '') out.push({ key: k, op: 'eq', value: v })
    }
    // projects 表叠加年份范围过滤
    if (isProjects) out.push(...yearScopeFilter(yearScope))
    // projects 金额快捷筛选：精确匹配（空值跳过）
    if (isProjects) {
      for (const [k, v] of Object.entries(numberFilters)) {
        const trimmed = (v || '').trim()
        if (trimmed !== '' && !isNaN(Number(trimmed))) {
          out.push({ key: k, op: 'eq', value: Number(trimmed) })
        }
      }
      // projects 合同签订时间月份区间：转成 'YYYY-MM-DD' 字符串按 between
      if (isProjects && signMonthRange && signMonthRange[0] && signMonthRange[1]) {
        const start = signMonthRange[0].startOf('month').format('YYYY-MM-DD')
        const end = signMonthRange[1].endOf('month').format('YYYY-MM-DD')
        out.push({ key: 'c_g', op: 'between', value: [start, end] })
      }
    }
    return [...out, ...advanced]
  }, [quick, advanced, yearScope, isProjects, numberFilters, signMonthRange])

  const load = () => {
    setLoading(true)
    api.query(sheet.key, {
      page, page_size: pageSize, fields: visibleFields, sort, order, filters, keyword,
    }).then((r) => {
      setRows(r.items)
      setTotal(r.total)
      setAggregates(r.aggregates || {})
    }).catch((e) => message.error(e.message || '查询失败')).finally(() => setLoading(false))
  }

  useEffect(() => { load() }, [sheet.key, page, pageSize, sort, order, filters, keyword, visibleFields])

  useEffect(() => {
    if (isProjects) return // projects 固定列，不走 localStorage
    localStorage.setItem(storageKey, JSON.stringify(visibleFields))
  }, [visibleFields, isProjects])

  const inlineSave = async (row: any, field: string, value: any) => {
    try {
      await api.update(sheet.key, row.id, { [field]: value, version: row.version })
      message.success('已保存')
      load()
      onChanged()
    } catch (e: any) {
      message.error(e.message || '保存失败，请刷新后重试')
    }
  }

  const doDelete = (row: any) => {
    Modal.confirm({
      title: '确认删除', content: `确定删除「${row[sheet.name_field] || row[sheet.key_field]}」吗？删除后可在操作日志中追溯。`,
      okText: '删除', okButtonProps: { danger: true },
      onOk: async () => {
        await api.remove(sheet.key, row.id)
        message.success('已删除')
        load()
        onChanged()
      },
    })
  }

  const doBulkDelete = () => {
    if (!selectedRowKeys.length) return message.warning('请先勾选记录')
    Modal.confirm({
      title: `批量删除 ${selectedRowKeys.length} 条`,
      content: '删除后可在操作日志中追溯，是否继续？',
      okText: '删除', okButtonProps: { danger: true },
      onOk: async () => {
        await api.bulkDelete(sheet.key, selectedRowKeys.map(Number))
        setSelectedRowKeys([])
        message.success('已删除')
        load()
        onChanged()
      },
    })
  }

  const chips: { label: string; onClose: () => void }[] = []
  for (const [k, v] of Object.entries(quick)) {
    const col = sheet.columns.find((c) => c.field === k)
    chips.push({ label: `${col?.header}: ${v}`, onClose: () => setQuick((q) => { const n = { ...q }; delete n[k]; return n }) })
  }
  // projects：金额快捷筛选 chips
  if (isProjects) {
    for (const f of PROJECTS_NUMBER_FILTERS) {
      const val = (numberFilters[f.key] || '').trim()
      if (val !== '') {
        chips.push({
          label: `${f.label}: ${val}`,
          onClose: () => setNumberFilters((prev) => { const n = { ...prev }; delete n[f.key]; return n }),
        })
      }
    }
    // projects：合同签订月份区间 chip
    if (signMonthRange && signMonthRange[0] && signMonthRange[1]) {
      chips.push({
        label: `合同签订: ${signMonthRange[0].format('YYYY-MM')} ~ ${signMonthRange[1].format('YYYY-MM')}`,
        onClose: () => setSignMonthRange(null),
      })
    }
  }
  advanced.forEach((f, i) => {
    const col = sheet.columns.find((c) => c.field === f.key)
    chips.push({
      label: `${col?.header || f.key} ${f.op} ${Array.isArray(f.value) ? f.value.join('~') : f.value ?? ''}`,
      onClose: () => setAdvanced((a) => a.filter((_, idx) => idx !== i)),
    })
  })
  accumKeywords.forEach((kw) => {
    chips.push({
      label: `关键词: ${kw}`,
      onClose: () => setAccumKeywords((prev) => prev.filter((k) => k !== kw)),
    })
  })

  return (
    <>
      <div className="data-sheet">
      <div className="workbook-toolbar">
        <Space wrap>
          <Typography.Text strong style={{ fontSize: 15 }}>{sheet.title}</Typography.Text>
          <Tag color="blue">{total.toLocaleString()} 条</Tag>
          <Button type="primary" icon={<PlusOutlined />} onClick={() => { setDrawer({ mode: 'create' }); setDrawerOpen(true) }}>新增</Button>
          {isAdmin && <Button danger icon={<DeleteOutlined />} onClick={doBulkDelete}>批量删除</Button>}
          {!isProjects && <Button icon={<ReloadOutlined />} onClick={load}>刷新</Button>}
        </Space>
      </div>
      <div className="workbook-filter">
        <Input.Search
          allowClear placeholder={accumMode ? '输入关键词后按回车叠加搜索' : '搜索编号 / 名称 / 发包单位'}
          style={{ width: 280 }}
          value={keywordInput} onChange={(e) => setKeywordInput(e.target.value)}
          onSearch={submitKeyword}
        />
        <Checkbox checked={accumMode} onChange={(e) => setAccumMode(e.target.checked)}>
          保留已有搜索结果
        </Checkbox>
        {isProjects && (
          <Select
            value={yearScope} style={{ width: 140 }} onChange={(v) => setYearScope(v)}
            options={[
              { value: 'current', label: '仅当年' },
              { value: '3y', label: '近三年数据' },
              { value: '5y', label: '近五年数据' },
              { value: 'all', label: '全部数据' },
            ]}
          />
        )}
        {quickFilterFields.map((d) => (
          <Select
            key={d.field} allowClear showSearch placeholder={d.label} style={{ width: 150 }}
            value={quick[d.field]} onChange={(v) => setQuick((q) => ({ ...q, [d.field]: v }))}
            options={(options[d.field] || []).map((v) => ({ value: v, label: String(v) }))}
            filterOption={(input, opt) => String(opt?.label ?? '').includes(input)}
          />
        ))}
        {isProjects && (
          <>
            {PROJECTS_NUMBER_FILTERS.map((f) => (
              <Input
                key={f.key}
                allowClear
                placeholder={f.label}
                style={{ width: 180 }}
                value={numberFilters[f.key] || ''}
                onChange={(e) => setNumberFilters((prev) => ({ ...prev, [f.key]: e.target.value }))}
              />
            ))}
            <DatePicker.RangePicker
                picker="month"
                value={signMonthRange as any}
                onChange={(v) => setSignMonthRange(v as any)}
                placeholder={['签订开始月', '签订结束月']}
                style={{ width: 240 }}
            />
          </>
        )}
        <Button icon={<FilterOutlined />} onClick={() => setFilterOpen(true)}>高级筛选</Button>
        {chips.length > 0 && (
          <Button size="small" onClick={() => {
            setQuick({}); setAdvanced([]); setAccumKeywords([]); setKeywordInput('')
            setNumberFilters({}); setSignMonthRange(null)
            if (isProjects) setYearScope('current') // 取消筛选 = 恢复默认当年
          }}>清空筛选</Button>
        )}
        {chips.map((c, i) => <Tag key={i} closable onClose={c.onClose} color="processing">{c.label}</Tag>)}
      </div>
      <WorkbookGrid
        sheet={sheet} rows={rows} loading={loading} total={total} page={page} pageSize={pageSize}
        sort={sort} order={order} visibleFields={visibleFields} selectedRowKeys={selectedRowKeys}
        selectedCell={selectedCell} isAdmin={isAdmin}
        highlightFields={isProjects ? HIGHLIGHT_FIELDS : []}
        disableInlineEdit={isProjects}
        noPagination={isProjects}
        onPageChange={(p, s) => { setPage(p); setPageSize(s) }}
        onSortChange={(f, o) => { setSort(f); setOrder(o); setPage(1) }}
        onSelectCell={setSelectedCell}
        onSelectionChange={setSelectedRowKeys}
        onView={(row) => { setDrawer({ mode: 'detail', id: row.id }); setDrawerOpen(true) }}
        onEdit={(row) => { setDrawer({ mode: 'edit', id: row.id }); setDrawerOpen(true) }}
        onDelete={doDelete}
        onInlineSave={inlineSave}
      />
      <SheetStatusBar total={total} filtered={total} selected={selectedRowKeys.length} aggregates={aggregates} metrics={sheet.metrics} />
      </div>

      <FilterBuilder sheet={sheet} open={filterOpen} onClose={() => setFilterOpen(false)}
        value={advanced} onApply={setAdvanced} />
      <RecordDrawer
        sheet={sheet} open={drawerOpen} mode={drawer.mode} recordId={drawer.id} isAdmin={isAdmin}
        onClose={() => setDrawerOpen(false)} onSaved={() => { load(); onChanged() }}
      />
    </>
  )
}
