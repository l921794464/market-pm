export interface ColumnMeta {
  letter: string
  field: string
  header: string
  type: 'text' | 'number' | 'date' | 'year'
  editable: boolean
  formula: boolean
  formula_proto?: string | null
  group: string
  group_label: string
  width: number
  number_format: string
}

export interface LedgerKind {
  key: 'invoice_amount' | 'invoice_date' | 'payment_amount' | 'payment_date'
  label: string
  type: 'number' | 'date'
}

export interface LedgerMeta {
  extra_field: string
  fixed_count: number
  kinds: LedgerKind[]
}

export interface PairMeta {
  n: number
  invoice_amount_field?: string
  invoice_amount_letter?: string
  invoice_date_field?: string
  invoice_date_letter?: string
  payment_amount_field?: string
  payment_amount_letter?: string
  payment_date_field?: string
  payment_date_letter?: string
  invoice_year_field?: string
  payment_year_field?: string
}

export interface ChartMeta {
  key: string
  title: string
  type: 'bar' | 'pie' | 'line'
  dimension: string
  metric?: string
  top_n?: number
}

export interface MetricMeta {
  field: string
  label: string
}

export interface SheetMeta {
  key: string
  title: string
  excel_name: string
  editable: boolean
  key_field: string
  key_header: string
  name_field: string
  folder: boolean
  folder_field?: string | null
  ledger?: LedgerMeta | null
  columns: ColumnMeta[]
  pairs: PairMeta[]
  default_visible: string[]
  metrics: MetricMeta[]
  dimensions: MetricMeta[]
  charts: ChartMeta[]
}

export interface MetaResponse {
  sheets: SheetMeta[]
  role: string
}

export interface UserInfo {
  id: number
  username: string
  display_name: string
  role: 'admin' | 'user'
  must_change_password?: boolean
}

export interface Filter {
  key: string
  op: string
  value?: any
}

export interface QueryResult {
  items: Record<string, any>[]
  total: number
  page: number
  page_size: number
  aggregates: Record<string, number>
}

export type RecordRow = Record<string, any>
