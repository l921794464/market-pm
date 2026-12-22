import EChart from './EChart'
import { baseTooltip, PALETTE, valueAxis } from './chartTheme'

export default function RankBarChart({ categories, values, name, height = 280 }: { categories: string[]; values: number[]; name: string; height?: number }) {
  const option = {
    color: [PALETTE[0]],
    tooltip: baseTooltip,
    grid: { left: 10, right: 24, top: 10, bottom: 8, containLabel: true },
    xAxis: valueAxis,
    yAxis: {
      type: 'category',
      data: [...categories].reverse(),
      axisLabel: { color: '#445', fontSize: 11, width: 150, overflow: 'truncate' },
      axisLine: { lineStyle: { color: '#dfe5ee' } },
      axisTick: { show: false },
    },
    series: [{
      type: 'bar', name, data: [...values].reverse(), barMaxWidth: 16,
      label: {
        show: true, position: 'right', fontSize: 10,
        formatter: (p: any) => Number(p.value || 0).toLocaleString('zh-CN', {
          minimumFractionDigits: 2, maximumFractionDigits: 2,
        }),
      },
    }],
  }
  return <EChart option={option} height={height} />
}
