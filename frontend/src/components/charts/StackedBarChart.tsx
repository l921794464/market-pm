import EChart from './EChart'
import { baseTooltip, categoryAxis, PALETTE, valueAxis } from './chartTheme'

export default function StackedBarChart({ categories, series, height = 280 }: { categories: string[]; series: { name: string; data: number[] }[]; height?: number }) {
  const option = {
    color: PALETTE,
    tooltip: baseTooltip,
    legend: { top: 0, textStyle: { fontSize: 11 } },
    grid: { left: 10, right: 18, top: 32, bottom: 8, containLabel: true },
    xAxis: { ...categoryAxis, data: categories },
    yAxis: valueAxis,
    series: series.map((s) => ({ name: s.name, type: 'bar', stack: 'total', barMaxWidth: 26, data: s.data })),
  }
  return <EChart option={option} height={height} />
}
