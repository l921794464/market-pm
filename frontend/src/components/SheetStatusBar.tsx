import type { MetricMeta } from '../api/types'
import { money } from './charts/chartTheme'

export default function SheetStatusBar({
  total, filtered, selected, aggregates, metrics,
}: {
  total: number
  filtered: number
  selected: number
  aggregates: Record<string, number>
  metrics: MetricMeta[]
}) {
  return (
    <div className="sheet-status">
      <span>共 {total.toLocaleString()} 条</span>
      <span>筛选后 {filtered.toLocaleString()} 条</span>
      {selected > 0 && <span>已选 {selected} 条</span>}
      <span style={{ flex: 1 }} />
      {metrics.map((m) => (
        <span key={m.field} style={{ fontVariantNumeric: 'tabular-nums' }}>
          {m.label}：<b style={{ color: '#1668dc' }}>{money(aggregates[m.field] || 0)}</b>
        </span>
      ))}
    </div>
  )
}
