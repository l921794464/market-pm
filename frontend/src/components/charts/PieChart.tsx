import EChart from './EChart'
import { PALETTE } from './chartTheme'

export default function PieChart({ data, height = 260 }: { data: { name: string; value: number }[]; height?: number }) {
  const option = {
    color: PALETTE,
    tooltip: {
      trigger: 'item',
      valueFormatter: (v: any) => {
        const n = Number(v || 0)
        // 整数（如项目个数、笔数）→ 不补小数位；金额（非整数）→ 两位小数
        if (Number.isInteger(n)) return n.toLocaleString('zh-CN')
        return n.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
      },
    },
    legend: { type: 'scroll', bottom: 0, textStyle: { fontSize: 11 } },
    series: [
      {
        type: 'pie',
        radius: ['42%', '68%'],
        center: ['50%', '45%'],
        avoidLabelOverlap: true,
        itemStyle: { borderColor: '#fff', borderWidth: 1 },
        label: { show: false },
        emphasis: { label: { show: true, fontSize: 12, fontWeight: 600 } },
        data,
      },
    ],
  }
  return <EChart option={option} height={height} />
}
