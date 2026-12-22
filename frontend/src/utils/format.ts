/**
 * 全局数字格式化工具（仅前端展示层使用，不修改原始数据）
 *
 * 规则：
 *  - 金额：保留两位小数，不足补零，超过四舍五入；千分位分隔
 *  - 百分比：保留整数位，四舍五入；附加 %
 */

export function formatMoney(v: any): string {
  if (v === null || v === undefined || v === '') return '-'
  const n = Number(v)
  if (!isFinite(n)) return String(v)
  return n.toLocaleString('zh-CN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })
}

/**
 * 百分比格式化。
 * 传入值约定：
 *  - 若 raw=true，表示传入的已是百分数（如 12.34 表示 12.34%），则只做四舍五入取整 + %
 *  - 否则按"小数形式"处理（0.1234 → 12%），即乘以 100 后取整
 */
export function formatPercent(v: any, raw = false): string {
  if (v === null || v === undefined || v === '') return '-'
  const n = Number(v)
  if (!isFinite(n)) return String(v)
  const pct = raw ? n : n * 100
  const rounded = Math.round(pct)
  return `${rounded}%`
}

/**
 * 通用数字（计数、整数等）格式化，千分位分隔
 */
export function formatInt(v: any): string {
  if (v === null || v === undefined || v === '') return '-'
  const n = Number(v)
  if (!isFinite(n)) return String(v)
  return n.toLocaleString('zh-CN', { maximumFractionDigits: 0 })
}
