import axios from 'axios'
import type { Filter, MetaResponse, QueryResult, RecordRow, UserInfo } from './types'

export const http = axios.create({
  baseURL: '/api',
  withCredentials: true,
  headers: { 'X-Requested-With': 'XMLHttpRequest' },
  timeout: 120000,
})

http.interceptors.response.use(
  (r) => r,
  (error) => {
    const status = error?.response?.status
    const detail = error?.response?.data?.detail
    if (status === 401 && !location.pathname.startsWith('/login')) {
      location.href = '/login'
    }
    return Promise.reject(Object.assign(error, { message: detail || error.message }))
  },
)

export const api = {
  login: (username: string, password: string) =>
    http.post<UserInfo>('/auth/login', { username, password }).then((r) => r.data),
  logout: () => http.post('/auth/logout').then((r) => r.data),
  me: () => http.get<UserInfo>('/auth/me').then((r) => r.data),
  changePassword: (old_password: string, new_password: string) =>
    http.post('/auth/change-password', { old_password, new_password }).then((r) => r.data),

  meta: () => http.get<MetaResponse>('/meta').then((r) => r.data),

  query: (sheet: string, payload: any) =>
    http.post<QueryResult>(`/sheets/${sheet}/query`, payload).then((r) => r.data),
  record: (sheet: string, id: number) =>
    http.get(`/sheets/${sheet}/${id}`).then((r) => r.data),
  create: (sheet: string, payload: RecordRow) =>
    http.post(`/sheets/${sheet}`, payload).then((r) => r.data),
  update: (sheet: string, id: number, payload: RecordRow) =>
    http.patch(`/sheets/${sheet}/${id}`, payload).then((r) => r.data),
  remove: (sheet: string, id: number) =>
    http.delete(`/sheets/${sheet}/${id}`).then((r) => r.data),
  bulkDelete: (sheet: string, ids: number[]) =>
    http.post(`/sheets/${sheet}/bulk-delete`, { ids }).then((r) => r.data),
  distinct: (sheet: string, column: string, keyword = '') =>
    http.get(`/sheets/${sheet}/distinct`, { params: { column, keyword } }).then((r) => r.data.values as any[]),

  valueExists: (sheet: string, field: string, value: string, excludeId?: number) =>
    http.get(`/sheets/${sheet}/exists`, { params: { field, value, exclude_id: excludeId || 0 } })
      .then((r) => r.data as { exists: boolean; id: number | null }),

  summary: (sheet: string, filters: Filter[], top_n = 10) =>
    http.post('/stats/summary', { sheet, filters, top_n }).then((r) => r.data),
  group: (sheet: string, group_by: string[], metrics: string[], filters: Filter[]) =>
    http.post('/stats/group', { sheet, group_by, metrics, filters }).then((r) => r.data),
  yearly: () => http.get('/stats/yearly').then((r) => r.data),

  analyzeImport: (file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return http.post('/excel/import/analyze', fd).then((r) => r.data)
  },
  executeImport: (job_id: string, mode: string, conflict: string) =>
    http.post('/excel/import/execute', { job_id, mode, conflict }).then((r) => r.data),
  importErrorsUrl: (jobId: string) => `/api/excel/import/${jobId}/errors`,
  exportUrl: () => '/api/excel/export',

  auditQuery: (payload: any) => http.post('/audit/query', payload).then((r) => r.data),
  auditRecord: (sheet: string, id: number) =>
    http.get(`/audit/record/${sheet}/${id}`).then((r) => r.data),

  users: () => http.get('/users').then((r) => r.data.items),
  createUser: (payload: any) => http.post('/users', payload).then((r) => r.data),
  updateUser: (id: number, payload: any) => http.patch(`/users/${id}`, payload).then((r) => r.data),

  settings: () => http.get('/settings').then((r) => r.data),
  saveSettings: (values: Record<string, string>) =>
    http.patch('/settings', { values }).then((r) => r.data),
  backups: () => http.get('/backups').then((r) => r.data.items),
  runBackup: () => http.post('/backups/run').then((r) => r.data),
  deleteBackup: (id: number) => http.delete(`/backups/${id}`).then((r) => r.data),
  restoreBackup: (id: number, password: string) =>
    http.post(`/backups/${id}/restore`, { password }).then((r) => r.data),

  folderPath: (sheet: string, id: number) =>
    http.get(`/folder/path/${sheet}/${id}`).then((r) => r.data),
  openFolder: (sheet: string, id: number) =>
    http.post(`/folder/open/${sheet}/${id}`).then((r) => r.data),
  shortcutUrl: (sheet: string, id: number) => `/api/folder/shortcut/${sheet}/${id}`,
  assistantUrl: () => '/api/folder/assistant',

  yidaOverview: () => http.get('/yida/overview').then((r) => r.data),
  yidaConfig: () => http.get('/yida/config').then((r) => r.data),
  yidaSaveConfig: (values: Record<string, string>) =>
    http.put('/yida/config', values).then((r) => r.data),
  yidaTest: () => http.post('/yida/test', null, { timeout: 60000 }).then((r) => r.data),
  yidaCompare: (set_key: string) =>
    http.post('/yida/compare', { set_key }, { timeout: 300000 }).then((r) => r.data),

  assistantStatus: () => http.get('/assistant/status').then((r) => r.data),
  assistantAsk: (question: string, use_llm = true, narrate = true,
    history?: { role: string; content: string }[], prev_plan?: any) =>
    http.post('/assistant/ask', { question, use_llm, narrate, history, prev_plan }, { timeout: 1800000 }).then((r) => r.data),
  // 流式自由对话（SSE）：逐块回调 onEvent({type, delta, model, message})
  assistantChatStream: async (
    question: string,
    history: { role: string; content: string }[],
    onEvent: (e: { type: 'thinking' | 'content' | 'done' | 'error' | 'meta'; delta?: string; model?: string; message?: string; rows?: number; columns?: string[]; source?: string }) => void,
  ) => {
    const resp = await fetch('/api/assistant/chat-stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
      credentials: 'include',
      body: JSON.stringify({ question, history }),
    })
    if (!resp.ok || !resp.body) {
      const detail = await resp.json().catch(() => ({}))
      throw new Error(detail?.detail || `流式请求失败 (${resp.status})`)
    }
    const reader = resp.body.getReader()
    const decoder = new TextDecoder('utf-8')
    let buffer = ''
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      // SSE 以空行分隔事件块
      let idx
      while ((idx = buffer.indexOf('\n\n')) >= 0) {
        const rawBlock = buffer.slice(0, idx)
        buffer = buffer.slice(idx + 2)
        let evt = ''
        let dataStr = ''
        for (const line of rawBlock.split('\n')) {
          if (line.startsWith('event:')) evt = line.slice(6).trim()
          else if (line.startsWith('data:')) dataStr += line.slice(5).trim()
        }
        if (!dataStr) continue
        try {
          const data = JSON.parse(dataStr)
          if (evt === 'thinking') onEvent({ type: 'thinking', delta: data.delta })
          else if (evt === 'content') onEvent({ type: 'content', delta: data.delta })
          else if (evt === 'done') onEvent({ type: 'done', model: data.model })
          else if (evt === 'meta') onEvent({ type: 'meta', rows: data.rows, columns: data.columns, source: data.source })
          else if (evt === 'error') onEvent({ type: 'error', message: data.message })
        } catch { /* 忽略解析失败的块 */ }
      }
    }
  },
  assistantReport: (question: string) =>
    http.post('/assistant/report', { question, use_llm: true, narrate: true },
      { timeout: 300000, responseType: 'blob' }).then((r) => r.data as Blob),

  // 开票回款明细表（替代原宽列）
  ledgerList: (projectId: number) =>
    http.get<any[]>(`/projects/${projectId}/ledger`).then((r) => r.data),
  ledgerAdd: (projectId: number, payload: { type: string; amount?: number | null; occurred_at?: string | null; note?: string | null }) =>
    http.post(`/projects/${projectId}/ledger`, payload).then((r) => r.data),
  ledgerDelete: (ledgerId: number) =>
    http.delete(`/projects/ledger/${ledgerId}`).then((r) => r.data),

  // 汇总看板专用接口
  dashboardSummary: (params: Record<string, any>) =>
    http.get('/dashboard/summary', { params }).then((r) => r.data),
  dashboardFilters: () =>
    http.get('/dashboard/filters').then((r) => r.data),
  dashboardRanking: (params: Record<string, any>) =>
    http.get('/dashboard/ranking', { params }).then((r) => r.data),
}
