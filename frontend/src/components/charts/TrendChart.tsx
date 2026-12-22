import EChart from './EChart'
import { baseTooltip, categoryAxis, PALETTE, valueAxis } from './chartTheme'

interface Series {
  name: string
  data: number[]
  type?: 'bar' | 'line'
  yAxisIndex?: number
}

export default function TrendChart({ categories, series, height = 280 }: { categories: string[]; series: Series[]; height?: number }) {
  const option = {
    color: PALETTE,
    tooltip: baseTooltip,
    legend: { top: 0, textStyle: { fontSize: 11 } },
    grid: { left: 10, right: 18, top: 32, bottom: 8, containLabel: true },
    xAxis: categoryAxis,
    yAxis: valueAxis,
    dataZoom: categories.length > 14 ? [{ type: 'inside' }, { type: 'slider', height: 14, bottom: 0 }] : undefined,
    series: series.map((s) => ({
      name: s.name,
      type: s.type || 'bar',
      smooth: true,
      barMaxWidth: 26,
      symbolSize: 4,
      data: s.data,
      yAxisIndex: s.yAxisIndex || 0,
    })),
  }
  const xAxis: any = { ...categoryAxis, data: categories }
  option.xAxis = xAxis
  return <EChart option={option} height={height} />
}
