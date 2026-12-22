import { useEffect, useMemo, useState } from 'react'
import { Col, DatePicker, Empty, Row, Select, Space, Spin, Table, Tag, Typography, message } from 'antd'
import type { Filter, MetaResponse, SheetMeta } from '../api/types'
import { api } from '../api/client'
import ChartCard from '../components/ChartCard'
import TrendChart from '../components/charts/TrendChart'
import PieChart from '../components/charts/PieChart'
import RankBarChart from '../components/charts/RankBarChart'
import StackedBarChart from '../components/charts/StackedBarChart'
import { formatMoney, formatInt } from '../utils/format'
import dayjs from 'dayjs'

const { RangePicker } = DatePicker

export default function DashboardPage() {
  const [meta, setMeta] = useState<MetaResponse | null>(null)
  const [summary, setSummary] = useState<any>(null)
  const [yearly, setYearly] = useState<any>(null)
  const [loading, setLoading] = useState(false)
  const [quick, setQuick] = useState<Record<string, any>>({})
  const [options, setOptions] = useState<Record<string, any[]>>({})
  const [groupBy, setGroupBy] = useState<string>('c_bz')
  const [metrics, setMetrics] = useState<string[]>(['c_k', 'c_n', 'c_o'])
  const [groupData, setGroupData] = useState<any>(null)

  // 新汇总看板状态
  const [dashSummary, setDashSummary] = useState<any>(null)
  const [dashFilters, setDashFilters] = useState<any>(null)
  const [ranking, setRanking] = useState<any>(null)
  const currentYear = new Date().getFullYear()

  // 筛选条件（默认全部 undefined → 后端自动补当前年；筛选框保持干净）
  const [filterYear, setFilterYear] = useState<number | undefined>(undefined)  // 承接年份
  const [filterSignYear, setFilterSignYear] = useState<number | undefined>(undefined)  // 签订年份
  const [filterClient, setFilterClient] = useState<string | undefined>(undefined)  // 甲方
  const [filterDept, setFilterDept] = useState<string | undefined>(undefined)  // 执行部门
  const [invoiceMonthRange, setInvoiceMonthRange] = useState<[any, any] | null>(null)
  const [paymentMonthRange, setPaymentMonthRange] = useState<[any, any] | null>(null)

  // 恢复默认值按钮
  const resetAll = () => {
    setFilterYear(undefined)
    setFilterSignYear(undefined)
    setFilterClient(undefined)
    setFilterDept(undefined)
    setInvoiceMonthRange(null)
    setPaymentMonthRange(null)
    message.success('已恢复默认值（本年度）')
  }

  const sheet: SheetMeta | undefined = meta?.sheets.find((s) => s.key === 'projects')
  const filters = useMemo<Filter[]>(() => Object.entries(quick)
    .filter(([, v]) => v !== undefined && v !== null && v !== '')
    .map(([k, v]) => ({ key: k, op: 'eq', value: v })), [quick])

  useEffect(() => {
    api.meta().then(setMeta).catch((e) => message.error(e.message))
    api.yearly().then(setYearly).catch(() => null)
    api.dashboardFilters().then(setDashFilters).catch(() => null)
  }, [])

  useEffect(() => {
    if (!sheet) return
    const dims = ['c_l', 'c_bz', 'c_bw', 'c_bx', 'c_f']
    Promise.all(dims.map((f) => api.distinct('projects', f).then((v) => [f, v] as const).catch(() => [f, []] as const)))
      .then((pairs) => setOptions(Object.fromEntries(pairs)))
  }, [sheet])

  // 新看板：加载汇总数据
  useEffect(() => {
    setLoading(true)
    const params: Record<string, any> = {}
    if (filterYear) params.year = filterYear  // undefined = 后端默认当前年
    if (filterSignYear) params.sign_year = filterSignYear
    if (filterClient) params.client = filterClient
    if (filterDept) params.dept = filterDept
    if (invoiceMonthRange?.[0]) params.invoice_month_from = invoiceMonthRange[0].format('YYYY-MM')
    if (invoiceMonthRange?.[1]) params.invoice_month_to = invoiceMonthRange[1].format('YYYY-MM')
    if (paymentMonthRange?.[0]) params.payment_month_from = paymentMonthRange[0].format('YYYY-MM')
    if (paymentMonthRange?.[1]) params.payment_month_to = paymentMonthRange[1].format('YYYY-MM')
    api.dashboardSummary(params)
      .then(setDashSummary)
      .catch((e) => message.error(e.message))
      .finally(() => setLoading(false))
  }, [filterYear, filterSignYear, filterClient, filterDept, invoiceMonthRange, paymentMonthRange])

  // 发包单位排名（联动筛选条件）
  useEffect(() => {
    const params: Record<string, any> = { metric: 'contract', top_n: 10 }
    if (filterYear) params.year = filterYear
    if (filterSignYear) params.sign_year = filterSignYear
    if (filterClient) params.client = filterClient
    if (filterDept) params.dept = filterDept
    api.dashboardRanking(params).then(setRanking).catch(() => null)
  }, [filterYear, filterSignYear, filterClient, filterDept])

  useEffect(() => {
    if (!sheet) return
    api.summary('projects', filters, 10).then(setSummary).catch(() => null)
  }, [JSON.stringify(filters), sheet])

  useEffect(() => {
    if (!sheet) return
    api.group('projects', [groupBy], metrics, filters).then(setGroupData).catch(() => null)
  }, [groupBy, metrics.join(','), JSON.stringify(filters), sheet])

  // 合同状态占比图联动：使用顶部筛选条件（默认承接年份=当前年）
  const [statusPieData, setStatusPieData] = useState<{ name: string; value: number }[] | null>(null)
  const [statusPieLoading, setStatusPieLoading] = useState(false)

  useEffect(() => {
    setStatusPieLoading(true)
    // 组装筛选条件：与 dashboard summary 的口径对齐
    const filters: Filter[] = []
    // 默认按承接年份过滤（未显式选择时用当前年）
    filters.push({ key: 'c_l', op: 'eq', value: filterYear ?? currentYear })
    if (filterClient) filters.push({ key: 'c_e', op: 'contains', value: filterClient })
    if (filterDept) filters.push({ key: 'c_bz', op: 'eq', value: filterDept })
    api.group('projects', ['c_f'], [], filters)
      .then((res) => {
        const rows = res.rows || []
        setStatusPieData(
          rows
            .filter((r: any) => r.c_f)
            .map((r: any) => ({ name: String(r.c_f), value: Number(r.count || 0) }))
        )
      })
      .catch(() => setStatusPieData([]))
      .finally(() => setStatusPieLoading(false))
  }, [filterYear, filterClient, filterDept, currentYear])

  if (!meta || !sheet) return <div style={{ padding: 80, textAlign: 'center' }}><Spin size="large" /></div>

  const s = yearly?.series || {}

  // ===== 近 5 年切片（历年图表默认显示最近 5 年） =====
  const allYears: number[] = yearly?.years || []
  const recent5 = allYears.slice(-5)
  const yearIdx = (y: number) => allYears.indexOf(y)
  const recentSlice = (arr?: number[]) => (arr || []).filter((_, i) => yearIdx(Number(allYears[i])) >= 0 && recent5.includes(Number(allYears[i])))
  const recentCategories = recent5.map(String)
  const groupRows = (groupData?.rows || []).map((r: any, i: number) => ({ ...r, key: i }))
  const groupColumns = [
    { title: groupData?.group_labels?.[0] || '分组', dataIndex: groupBy, key: groupBy, render: (v: any) => v || '(空)' },
    { title: '记录数', dataIndex: 'count', key: 'count', align: 'right' as const },
    ...metrics.map((m) => ({
      title: sheet.metrics.find((x) => x.field === m)?.label || m,
      dataIndex: m, key: m, align: 'right' as const,
      render: (v: any) => v == null ? '-' : formatMoney(v),
    })),
  ]

  // 新 KPI 配置
  const kpiList = dashSummary?.metrics || {}
  const kpiCards = [
    { label: '合同额', value: kpiList.contract_amt, color: '#1677ff' },
    { label: '市场部产值', value: kpiList.market_output, color: '#52c41a' },
    { label: '测绘产值', value: kpiList.survey_output, color: '#722ed1' },
    { label: '勘察产值', value: kpiList.investigate_output, color: '#fa8c16' },
    { label: '设计产值', value: kpiList.design_output, color: '#eb2f96' },
    { label: '其他产值', value: kpiList.other_output, color: '#13c2c2' },
    { label: '开票金额', value: kpiList.invoice_amt, color: '#fa541c' },
    { label: '回款金额', value: kpiList.payment_amt, color: '#a0d911' },
    { label: '未签合同预算', value: kpiList.unsigned_budget, color: '#8c8c8c' },
    { label: '分包总欠款', value: kpiList.subcontract_debt, color: '#f5222d' },
    { label: '劳务分包欠款', value: kpiList.labor_debt, color: '#cf1322' },
  ]

  // 产值构成饼图数据
  const outputPieData = [
    { name: '测绘', value: kpiList.survey_output || 0 },
    { name: '勘察', value: kpiList.investigate_output || 0 },
    { name: '设计', value: kpiList.design_output || 0 },
    { name: '其他', value: kpiList.other_output || 0 },
  ].filter(d => d.value > 0)

  // 开票回款月度趋势
  const invoiceMonths = Object.keys(dashSummary?.invoice_by_month || {}).sort()
  const paymentMonths = Object.keys(dashSummary?.payment_by_month || {}).sort()
  const allMonths = Array.from(new Set([...invoiceMonths, ...paymentMonths])).sort()

  return (
    <Spin spinning={loading}>
      <div className="dashboard" style={{ overflowY: 'auto', maxHeight: 'calc(100vh - 100px)', paddingBottom: 24 }}>
        {/* ===== 顶部筛选区 ===== */}
        <div className="panel">
          <div className="panel-title">
            <span>汇总看板（默认本年度）</span>
            <Space wrap>
              <Select
                allowClear
                showSearch
                placeholder="承接年份"
                style={{ width: 110 }}
                value={filterYear}
                onChange={(v) => setFilterYear(v || undefined)}
                options={(dashFilters?.years || []).map((v: number) => ({ value: v, label: `${v}年` }))}
              />
              <Select
                allowClear
                showSearch
                placeholder="签订年份"
                style={{ width: 110 }}
                value={filterSignYear}
                onChange={setFilterSignYear}
                options={(dashFilters?.years || []).map((v: number) => ({ value: v, label: `${v}年` }))}
              />
              <Select
                allowClear
                showSearch
                placeholder="甲方单位"
                style={{ width: 200 }}
                value={filterClient}
                onChange={setFilterClient}
                options={(dashFilters?.clients || []).map((v: string) => ({ value: v, label: v }))}
                filterOption={(input, option) => String(option?.label || '').toLowerCase().includes(input.toLowerCase())}
              />
              <Select
                allowClear
                showSearch
                placeholder="执行部门"
                style={{ width: 170 }}
                value={filterDept}
                onChange={setFilterDept}
                options={(dashFilters?.depts || []).map((v: string) => ({ value: v, label: v }))}
              />
              <RangePicker
                picker="month"
                placeholder={['开票起', '开票止']}
                style={{ width: 200 }}
                value={invoiceMonthRange as any}
                onChange={(dates) => setInvoiceMonthRange(dates as any)}
              />
              <RangePicker
                picker="month"
                placeholder={['回款起', '回款止']}
                style={{ width: 200 }}
                value={paymentMonthRange as any}
                onChange={(dates) => setPaymentMonthRange(dates as any)}
              />
              <button
                onClick={resetAll}
                style={{ padding: '4px 12px', border: '1px solid #d9d9d9', borderRadius: 6, background: '#fff', cursor: 'pointer' }}
              >
                恢复默认值
              </button>
            </Space>
          </div>

          {/* ===== KPI 卡片（默认当年数据） ===== */}
          <div className="kpi-grid" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(180px, 1fr))' }}>
            {kpiCards.map((kpi) => (
              <div className="agg-card" key={kpi.label} style={{ borderTop: `3px solid ${kpi.color}` }}>
                <div className="agg-label">{kpi.label}</div>
                <div className="agg-value" style={{ color: kpi.color }}>{formatMoney(kpi.value || 0)}</div>
              </div>
            ))}
          </div>
        </div>

        {/* ===== 图表区 ===== */}
        <Row gutter={[12, 12]} justify="center">
          {/* 年度趋势（保留原有） */}
          <Col span={12}>
            <ChartCard title="年度趋势（合同额 / 开票 / 回款）">
              <TrendChart height={300}
                categories={recentCategories}
                series={[
                  { name: '合同额', data: recentSlice(s.contract), type: 'bar' },
                  { name: '开票金额', data: recentSlice(s.invoice), type: 'line' },
                  { name: '回款金额', data: recentSlice(s.payment), type: 'line' },
                ]}
              />
            </ChartCard>
          </Col>

          {/* 新增：产值构成饼图 */}
          <Col span={12}>
            <ChartCard title="产值构成">
              {outputPieData.length > 0 ? (
                <PieChart height={300} data={outputPieData} />
              ) : <Empty description="暂无数据" />}
            </ChartCard>
          </Col>

          {/* 新增：开票回款月度趋势 */}
          <Col span={12}>
            <ChartCard title="开票/回款月度趋势">
              {allMonths.length > 0 ? (
                <TrendChart height={280}
                  categories={allMonths}
                  series={[
                    { name: '开票金额', data: allMonths.map(m => dashSummary?.invoice_by_month?.[m] || 0), type: 'bar' },
                    { name: '回款金额', data: allMonths.map(m => dashSummary?.payment_by_month?.[m] || 0), type: 'line' },
                  ]}
                />
              ) : <Empty description="暂无月度数据" />}
            </ChartCard>
          </Col>

          {/* 新增：发包单位排名 */}
          <Col span={12}>
            <ChartCard title="发包单位合同额排名（Top 10）">
              {ranking?.categories?.length > 0 ? (
                <RankBarChart height={320}
                  name="合同额"
                  categories={ranking.categories}
                  values={ranking.values}
                />
              ) : <Empty description="暂无排名数据" />}
            </ChartCard>
          </Col>

          {/* 合同状态占比（与顶部筛选条件联动） */}
          <Col span={12}>
            <ChartCard title="合同状态占比">
              <Spin spinning={statusPieLoading} size="small">
                {statusPieData && statusPieData.length > 0 ? (
                  <PieChart height={280} data={statusPieData} />
                ) : (
                  <Empty description={statusPieLoading ? '加载中…' : '当前筛选条件下暂无合同数据'} />
                )}
              </Spin>
            </ChartCard>
          </Col>

          {/* 历年产值构成（保留原有） */}
          <Col span={12}>
            <ChartCard title="历年产值构成（测绘/勘察/设计/其他）">
              <StackedBarChart height={280}
                categories={recentCategories}
                series={[
                  { name: '测绘', data: recentSlice(s.survey) },
                  { name: '勘察', data: recentSlice(s.geology) },
                  { name: '设计', data: recentSlice(s.design) },
                  { name: '其他', data: recentSlice(s.other) },
                ]}
              />
            </ChartCard>
          </Col>

          {/* 历年回款率（保留原有） */}
          <Col span={12}>
            <ChartCard title="历年回款率（回款/开票）">
              <TrendChart height={280}
                categories={recentCategories}
                series={[{
                  name: '回款率%', type: 'line',
                  data: recentSlice(s.invoice).map((v: number, i: number) => v ? Math.round(((recentSlice(s.payment)?.[i] || 0) / v) * 1000) / 10 : 0),
                }]}
              />
            </ChartCard>
          </Col>

          {/* 未签合同预算与欠款（保留原有） */}
          <Col span={12}>
            <ChartCard title="未签合同预算与欠款（历年）">
              <TrendChart height={260}
                categories={recentCategories}
                series={[
                  { name: '未签合同预算', data: recentSlice(s.budget), type: 'bar' },
                  { name: '分包总欠款', data: recentSlice(s.sub_arrears), type: 'line' },
                  { name: '劳务分包欠款', data: recentSlice(s.labor_arrears), type: 'line' },
                ]}
              />
            </ChartCard>
          </Col>
        </Row>

        {/* ===== 历年统计明细（已合并进来） ===== */}
        {yearly?.rows?.length > 0 && (
          <div className="panel">
            <div className="panel-title">
              <span>历年统计明细</span>
              <span style={{ fontSize: 12, color: '#8a94a6' }}>共 {yearly.rows.length} 个年度</span>
            </div>
            <Table
              size="small" bordered pagination={false} scroll={{ x: 'max-content', y: 320 }}
              dataSource={(yearly.rows || []).slice().sort((a: any, b: any) => (b.c_a || 0) - (a.c_a || 0)).map((r: any, i: number) => ({ ...r, key: i }))}
              columns={(yearly.columns || []).map((c: any) => ({
                title: c.header, dataIndex: c.field, key: c.field,
                render: (v: any) => v == null || v === '' ? '' : typeof v === 'number' ? v.toLocaleString('zh-CN', { maximumFractionDigits: 2 }) : String(v),
              }))}
            />
          </div>
        )}

        {/* ===== 维度分组汇总（保留原有） ===== */}
        <div className="panel">
          <div className="panel-title">
            <span>维度分组汇总</span>
            <Space>
              <Select style={{ width: 180 }} value={groupBy} onChange={setGroupBy}
                options={sheet.dimensions.map((d) => ({ value: d.field, label: d.label }))} />
              <Select mode="multiple" style={{ minWidth: 280 }} value={metrics} onChange={setMetrics}
                options={sheet.metrics.map((m) => ({ value: m.field, label: m.label }))} />
              <Tag color="blue">与上方筛选联动</Tag>
            </Space>
          </div>
          <Table size="small" bordered pagination={false} columns={groupColumns as any} dataSource={groupRows} scroll={{ x: 'max-content', y: 360 }} />
        </div>
      </div>
    </Spin>
  )
}
