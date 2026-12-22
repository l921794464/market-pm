export const PALETTE = ['#1668dc', '#36a3f7', '#13c2c2', '#52c41a', '#faad14', '#f5222d', '#9254de', '#eb2f96', '#fa8c16', '#2f54eb']

export const money = (v: number | null | undefined) => {
  const n = Number(v || 0)
  if (Math.abs(n) >= 10000) return (n / 10000).toFixed(1) + ' 万'
  return n.toFixed(0)
}

export const axisMoney = (v: number) => {
  const n = Number(v || 0)
  if (Math.abs(n) >= 100000000) return (n / 100000000).toFixed(1) + '亿'
  if (Math.abs(n) >= 10000) return (n / 10000).toFixed(0) + '万'
  return String(n)
}

export const baseTooltip = {
  trigger: 'axis' as const,
  valueFormatter: (v: any) => (v == null ? '-' : Number(v).toLocaleString('zh-CN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })),
}

export const categoryAxis = {
  type: 'category' as const,
  axisLabel: { color: '#6b7688', fontSize: 11 },
  axisLine: { lineStyle: { color: '#dfe5ee' } },
  axisTick: { show: false },
}

export const valueAxis = {
  type: 'value' as const,
  axisLabel: { color: '#6b7688', fontSize: 11, formatter: axisMoney },
  splitLine: { lineStyle: { color: '#eef2f8' } },
}
