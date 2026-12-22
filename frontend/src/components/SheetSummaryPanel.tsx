import { useEffect, useMemo, useState } from 'react'
import { Col, Drawer, Empty, Row, Spin, Statistic, Tag } from 'antd'
import type { Filter, SheetMeta } from '../api/types'
import { api } from '../api/client'
import ChartCard from './ChartCard'
import TrendChart from './charts/TrendChart'
import PieChart from './charts/PieChart'
import RankBarChart from './charts/RankBarChart'
import { money } from './charts/chartTheme'
import { formatMoney } from '../utils/format'

export default function SheetSummaryPanel({
  sheet, filters, open, onClose,
}: {
  sheet: SheetMeta
  filters: Filter[]
  open: boolean
  onClose: () => void
}) {
  const [data, setData] = useState<any>(null)
  const [loading, setLoading] = useState(false)
  const filterKey = useMemo(() => JSON.stringify(filters), [filters])

  useEffect(() => {
    if (!open) return
    setLoading(true)
    api.summary(sheet.key, filters, 10)
      .then(setData)
      .catch(() => setData(null))
      .finally(() => setLoading(false))
  }, [open, filterKey, sheet.key])

  return (
    <Drawer title={`${sheet.title} · 汇总图表`} width={1080} open={open} onClose={onClose} destroyOnClose>
      <Spin spinning={loading}>
        {!data ? <Empty description="暂无汇总数据" /> : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <div className="kpi-grid">
              {sheet.metrics.map((m) => (
                <div className="agg-card" key={m.field}>
                  <div className="agg-label">{m.label}</div>
                  <div className="agg-value">{formatMoney(data.kpi?.[m.field] || 0)}</div>
                </div>
              ))}
            </div>

            {data.trend && (
              <ChartCard title="年度趋势（合同额 / 开票 / 回款）" extra={<Tag color="blue">与当前筛选联动</Tag>}>
                <TrendChart
                  categories={data.trend.categories}
                  series={[
                    { name: '合同额', data: data.trend.contract || [], type: 'bar' as const },
                    { name: '开票金额', data: data.trend.invoice || [], type: 'line' as const },
                    { name: '回款金额', data: data.trend.payment || [], type: 'line' as const },
                  ].filter((s) => (s.data as number[]).length > 0)}
                  height={300}
                />
              </ChartCard>
            )}

            <Row gutter={[12, 12]}>
              {(data.charts || []).map((c: any) => (
                <Col span={12} key={c.key}>
                  <ChartCard title={`${c.title}（${c.metric_label || '记录数'}）`}>
                    {c.type === 'pie' ? (
                      <PieChart data={c.categories.map((name: string, i: number) => ({ name, value: c.values[i] }))} height={280} />
                    ) : (
                      <RankBarChart categories={c.categories} values={c.values} name={c.metric_label || '数值'} height={280} />
                    )}
                  </ChartCard>
                </Col>
              ))}
            </Row>
          </div>
        )}
      </Spin>
    </Drawer>
  )
}
