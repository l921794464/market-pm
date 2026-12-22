import { useEffect, useState } from 'react'
import {
  Button, DatePicker, Descriptions, Divider, Drawer, Empty, Input, Select,
  Space, Table, Tag, Typography, message,
} from 'antd'
import {
  CheckCircleOutlined, CloseCircleOutlined, DownloadOutlined, ReloadOutlined, SearchOutlined,
} from '@ant-design/icons'
import { api } from '../api/client'

// ──────────────────────────────────────────────
// 语义化字典
// ──────────────────────────────────────────────

const ACTION_LABELS: Record<string, string> = {
  LOGIN: '登录', LOGIN_FAILED: '登录失败', LOGOUT: '退出登录',
  CREATE: '新建', UPDATE: '更新', DELETE: '删除',
  IMPORT: '数据导入', IMPORT_ANALYZE: '导入校验', EXPORT: '导出数据',
  OPEN_FOLDER: '打开项目资料', BACKUP: '数据备份', BACKUP_CLEANUP: '删除备份',
  RESTORE: '数据恢复', RECALCULATE: '重新计算',
  USER_CREATE: '新建账号', USER_UPDATE: '修改账号', PASSWORD_CHANGE: '修改密码',
  SETTINGS_UPDATE: '修改系统设置',
  assistant_ask: 'AI问答', assistant_report: 'AI生成报告',
  yida_config_update: '修改宜搭配置', yida_compare: '宜搭数据对比',
}

const ACTION_COLORS: Record<string, string> = {
  LOGIN: 'green', LOGIN_FAILED: 'red', LOGOUT: 'default',
  CREATE: 'green', UPDATE: 'blue', DELETE: 'red',
  IMPORT: 'purple', IMPORT_ANALYZE: 'cyan', EXPORT: 'geekblue',
  OPEN_FOLDER: 'orange', BACKUP: 'default', BACKUP_CLEANUP: 'red',
  RESTORE: 'warning', RECALCULATE: 'cyan',
  USER_CREATE: 'green', USER_UPDATE: 'blue', PASSWORD_CHANGE: 'orange',
  SETTINGS_UPDATE: 'gold',
}

const RESOURCE_LABELS: Record<string, string> = {
  projects: '承接项目总表', fb: '发布管理表', multi: '多项目表',
  excel: 'Excel导入/导出', audit: '操作日志', auth: '认证/登录',
  user: '用户账号', settings: '系统设置', backup: '数据备份',
  assistant: 'AI助手', yida: '宜搭数据',
}

const ACTION_OPTIONS = Object.entries(ACTION_LABELS).map(([value, label]) => ({ value, label }))
const RESOURCE_OPTIONS = Object.entries(RESOURCE_LABELS).map(([value, label]) => ({ value, label }))

// ──────────────────────────────────────────────
// 工具函数
// ──────────────────────────────────────────────

function safeParse(raw: any): any {
  if (raw == null || raw === '') return null
  if (typeof raw === 'object') return raw
  try { return JSON.parse(raw) } catch { return null }
}

function fmtVal(v: any): string {
  if (v === null || v === undefined || v === '') return '空'
  if (typeof v === 'number') return v.toLocaleString()
  return String(v)
}

function fieldLabel(detail: any, field: string): string {
  // 优先从 detail.changes[field].label 取，回退到 field 本身
  return detail?.changes?.[field]?.label || field
}

// ──────────────────────────────────────────────
// 变更差异渲染组件
// ──────────────────────────────────────────────

function ChangeList({ changes }: { changes: Record<string, { label: string; old: any; new: any }> }) {
  const entries = Object.entries(changes)
  if (entries.length === 0) return null
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
      {entries.map(([field, ch]) => (
        <div
          key={field}
          style={{
            display: 'flex', alignItems: 'baseline', gap: 8, flexWrap: 'wrap',
            background: '#f6f8fb', padding: '8px 12px', borderRadius: 6,
            borderLeft: '3px solid #1677ff',
          }}
        >
          <Typography.Text strong style={{ fontSize: 13, whiteSpace: 'nowrap' }}>
            {ch.label || field}
          </Typography.Text>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            由
          </Typography.Text>
          <Typography.Text style={{ fontSize: 13, color: '#cf1322', textDecoration: 'line-through' }}>
            {fmtVal(ch.old)}
          </Typography.Text>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            改为
          </Typography.Text>
          <Typography.Text style={{ fontSize: 13, color: '#389e0d', fontWeight: 500 }}>
            {fmtVal(ch.new)}
          </Typography.Text>
        </div>
      ))}
    </div>
  )
}

function SnapshotList({ snapshot }: { snapshot: Record<string, any> }) {
  const entries = Object.entries(snapshot).filter(([, v]) => v !== null && v !== '')
  if (entries.length === 0) return <Typography.Text type="secondary">无快照数据</Typography.Text>
  return (
    <Descriptions size="small" column={2} bordered>
      {entries.map(([k, v]) => (
        <Descriptions.Item key={k} label={k} style={{ fontSize: 12 }}>
          {typeof v === 'object' ? JSON.stringify(v) : String(v)}
        </Descriptions.Item>
      ))}
    </Descriptions>
  )
}

// 通用 key-value 渲染（用于无法归类的明细）
function KeyValueList({ data }: { data: Record<string, any> }) {
  const entries = Object.entries(data)
  if (entries.length === 0) return null
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
      {entries.map(([k, v]) => (
        <div key={k} style={{ display: 'flex', gap: 8, fontSize: 13, lineHeight: '22px' }}>
          <Typography.Text type="secondary" style={{ minWidth: 100, whiteSpace: 'nowrap' }}>{k}</Typography.Text>
          <Typography.Text style={{ wordBreak: 'break-all' }}>{typeof v === 'object' ? JSON.stringify(v) : fmtVal(v)}</Typography.Text>
        </div>
      ))}
    </div>
  )
}

// ──────────────────────────────────────────────
// 详情抽屉
// ──────────────────────────────────────────────

function DetailDrawer({ log, onClose }: { log: any; onClose: () => void }) {
  if (!log) return null
  const detail = safeParse(log.detail)
  const actionLabel = ACTION_LABELS[log.action] || log.action
  const actionColor = ACTION_COLORS[log.action] || 'default'
  const resourceLabel = RESOURCE_LABELS[log.resource_type] || log.resource_type || '-'

  // 根据操作类型决定布局
  const hasChanges = detail?.changes && typeof detail.changes === 'object' && !Array.isArray(detail.changes)
  const hasSnapshot = detail?.snapshot && typeof detail.snapshot === 'object'

  // 非 changes/snapshot 类型提取通用 KV
  const generalKV: Record<string, any> = {}
  if (detail && typeof detail === 'object') {
    for (const [k, v] of Object.entries(detail)) {
      if (k === 'changes' || k === 'snapshot' || k === 'title' || k === 'folder_paths_synced') continue
      generalKV[k] = v
    }
  }

  return (
    <Drawer
      title={
        <Space>
          <Tag color={actionColor}>{actionLabel}</Tag>
          <span style={{ fontSize: 14 }}>{resourceLabel}</span>
          {log.resource_key && <Typography.Text type="secondary" style={{ fontSize: 13 }}>· {log.resource_key}</Typography.Text>}
        </Space>
      }
      width={680}
      open={!!log}
      onClose={onClose}
      destroyOnClose
    >
      {/* ── 核心信息 ── */}
      <Descriptions
        size="small"
        column={2}
        bordered
        style={{ marginBottom: 16 }}
        items={[
          { key: 'time', label: '操作时间', children: <span style={{ fontFamily: 'Consolas, monospace', fontSize: 13 }}>{log.created_at}</span> },
          { key: 'user', label: '操作人', children: <Tag color="blue">{log.username}</Tag> },
          { key: 'action', label: '操作类型', children: <Tag color={actionColor}>{actionLabel}</Tag> },
          { key: 'result', label: '操作结果', children: log.result === 'success'
            ? <Tag icon={<CheckCircleOutlined />} color="green">成功</Tag>
            : <Tag icon={<CloseCircleOutlined />} color="red">失败</Tag> },
          { key: 'resource', label: '操作对象', children: `${resourceLabel}${log.resource_key ? ` · ${log.resource_key}` : ''}` },
          { key: 'ip', label: '来源 IP', children: <span style={{ fontFamily: 'Consolas, monospace', fontSize: 13 }}>{log.ip || '-'}</span> },
        ]}
      />

      {/* ── 变更差异（UPDATE 类操作）── */}
      {hasChanges && (
        <>
          <Divider orientation="left" style={{ fontSize: 13, margin: '16px 0 8px' }}>
            变更明细（{Object.keys(detail.changes).length} 项）
          </Divider>
          <ChangeList changes={detail.changes} />
        </>
      )}

      {/* ── 删除快照（DELETE 类操作）── */}
      {hasSnapshot && (
        <>
          <Divider orientation="left" style={{ fontSize: 13, margin: '16px 0 8px' }}>
            删除前数据快照
          </Divider>
          <SnapshotList snapshot={detail.snapshot} />
        </>
      )}

      {/* ── 通用明细 ── */}
      {Object.keys(generalKV).length > 0 && (
        <>
          <Divider orientation="left" style={{ fontSize: 13, margin: '16px 0 8px' }}>
            操作详情
          </Divider>
          <KeyValueList data={generalKV} />
        </>
      )}

      {/* ── 路径同步计数 ── */}
      {detail?.folder_paths_synced && (
        <>
          <Divider orientation="left" style={{ fontSize: 13, margin: '16px 0 8px' }}>
            联动结果
          </Divider>
          <Typography.Text>
            已自动批量同步 <Tag color="blue">{detail.folder_paths_synced}</Tag> 条项目资料路径
          </Typography.Text>
        </>
      )}

      {/* ── 空状态 ── */}
      {!hasChanges && !hasSnapshot && Object.keys(generalKV).length === 0 && !detail?.folder_paths_synced && (
        <Empty description="该操作无额外明细数据" style={{ marginTop: 40 }} />
      )}
    </Drawer>
  )
}

// ──────────────────────────────────────────────
// 主页面
// ──────────────────────────────────────────────

export default function AuditLogsPage() {
  const [data, setData] = useState<any[]>([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(false)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(50)
  const [filters, setFilters] = useState<any>({})
  const [detail, setDetail] = useState<any>(null)

  const load = () => {
    setLoading(true)
    api.auditQuery({ page, page_size: pageSize, ...filters })
      .then((r) => { setData(r.items); setTotal(r.total) })
      .catch((e) => message.error(e.message))
      .finally(() => setLoading(false))
  }

  useEffect(() => { load() }, [page, pageSize, JSON.stringify(filters)])

  const exportUrl = () => {
    const q = new URLSearchParams()
    Object.entries(filters).forEach(([k, v]) => { if (v) q.set(k, String(v)) })
    return `/api/audit/export?${q.toString()}`
  }

  return (
    <div className="dashboard">
      <div className="panel">
        <div className="panel-title">
          <span>操作日志</span>
          <Space>
            <Button icon={<ReloadOutlined />} onClick={load}>刷新</Button>
            <Button icon={<DownloadOutlined />} href={exportUrl()}>导出日志</Button>
          </Space>
        </div>
        <Space wrap style={{ marginBottom: 10 }}>
          <Input allowClear placeholder="账号" style={{ width: 130 }} value={filters.username}
            onChange={(e) => setFilters((f: any) => ({ ...f, username: e.target.value }))} />
          <Select allowClear showSearch placeholder="操作类型" style={{ width: 150 }} value={filters.action}
            onChange={(v) => setFilters((f: any) => ({ ...f, action: v }))}
            options={ACTION_OPTIONS} />
          <Select allowClear showSearch placeholder="操作对象" style={{ width: 150 }} value={filters.resource_type}
            onChange={(v) => setFilters((f: any) => ({ ...f, resource_type: v }))}
            options={RESOURCE_OPTIONS} />
          <Select allowClear placeholder="结果" style={{ width: 100 }} value={filters.result}
            onChange={(v) => setFilters((f: any) => ({ ...f, result: v }))}
            options={[{ value: 'success', label: '成功' }, { value: 'failed', label: '失败' }]} />
          <DatePicker.RangePicker
            onChange={(v: any) => setFilters((f: any) => ({
              ...f,
              date_from: v?.[0] ? v[0].format('YYYY-MM-DD') : undefined,
              date_to: v?.[1] ? v[1].format('YYYY-MM-DD') : undefined,
            }))}
          />
          <Input allowClear placeholder="关键词" style={{ width: 190 }} value={filters.keyword}
            onChange={(e) => setFilters((f: any) => ({ ...f, keyword: e.target.value }))}
            onPressEnter={() => { setPage(1); load() }}
            prefix={<SearchOutlined />} />
          <Button type="primary" onClick={() => { setPage(1); load() }}>查询</Button>
          <Button onClick={() => setFilters({})}>重置</Button>
        </Space>
        <Table
          size="small" bordered rowKey="id" loading={loading} dataSource={data}
          pagination={{
            current: page, pageSize, total, showSizeChanger: true,
            showTotal: (t) => `共 ${t} 条`,
            onChange: (p, s) => { setPage(p); setPageSize(s) },
          }}
          columns={[
            {
              title: '操作时间', dataIndex: 'created_at', width: 165,
              render: (v: string) => <span style={{ fontFamily: 'Consolas, monospace', fontSize: 12 }}>{v}</span>,
            },
            {
              title: '操作人', dataIndex: 'username', width: 110,
              render: (v: string) => <Tag color="blue">{v}</Tag>,
            },
            {
              title: '操作类型', dataIndex: 'action', width: 100,
              render: (v: string, r: any) => (
                <Tag color={r.result === 'failed' ? 'red' : (ACTION_COLORS[v] || 'blue')}>
                  {ACTION_LABELS[v] || v}
                </Tag>
              ),
            },
            {
              title: '操作对象', dataIndex: 'resource_type', width: 120,
              render: (v: string) => RESOURCE_LABELS[v] || v || '-',
            },
            { title: '对象标识', dataIndex: 'resource_key', width: 170, ellipsis: true },
            {
              title: '结果', dataIndex: 'result', width: 70,
              render: (v: string) => v === 'success'
                ? <Tag icon={<CheckCircleOutlined />} color="green">成功</Tag>
                : <Tag icon={<CloseCircleOutlined />} color="red">失败</Tag>,
            },
            {
              title: '来源 IP', dataIndex: 'ip', width: 120,
              render: (v: string) => <span style={{ fontFamily: 'Consolas, monospace', fontSize: 12 }}>{v || '-'}</span>,
            },
            {
              title: '详情', key: 'detail', width: 80,
              render: (_: any, r: any) => <Button size="small" type="link" onClick={() => setDetail(r)}>查看</Button>,
            },
          ]}
          scroll={{ x: 1000 }}
        />
      </div>

      <DetailDrawer log={detail} onClose={() => setDetail(null)} />
    </div>
  )
}
