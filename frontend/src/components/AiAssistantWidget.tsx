import { useEffect, useMemo, useRef, useState } from 'react'
import { Badge, Button, Drawer, Empty, FloatButton, Input, Space, Spin, Table, Tag, Tooltip, Typography, message } from 'antd'
import { ClearOutlined, FileWordOutlined, RobotOutlined, SendOutlined } from '@ant-design/icons'
import { api } from '../api/client'
import { formatMoney } from '../utils/format'
import EChart from './charts/EChart'

const { Text, Paragraph } = Typography

type Msg = {
  role: 'user' | 'assistant'
  text: string
  thinking?: string
  question?: string
  table?: { columns: any[]; rows: any[] }
  chart?: { type?: string; categories: string[]; values: number[]; label: string } | null
  meta?: any
  hint?: string[]
  plan?: any
  dataRows?: number  // 后端查到的真实数据行数（流式 meta 事件）
}

function buildOption(chart: any) {
  const type = chart.type || 'bar'
  if (type === 'pie') {
    return {
      tooltip: { trigger: 'item' },
      legend: { bottom: 0, textStyle: { fontSize: 10 } },
      series: [{
        type: 'pie', radius: ['30%', '62%'], center: ['50%', '42%'],
        data: chart.categories.map((c: string, i: number) => ({ name: c, value: chart.values[i] })),
        label: { fontSize: 10 },
      }],
    }
  }
  return {
    tooltip: { trigger: 'axis' },
    grid: { left: 6, right: 10, top: 18, bottom: 8, containLabel: true },
    xAxis: { type: 'category', data: chart.categories, axisLabel: { fontSize: 10, rotate: 28, interval: 0 } },
    yAxis: { type: 'value', axisLabel: { fontSize: 10 } },
    series: [{ type: type === 'line' ? 'line' : 'bar', data: chart.values, name: chart.label,
      smooth: true, barMaxWidth: 26, itemStyle: { color: '#1677ff' } }],
  }
}

const EXAMPLES = [
  '今年合同额合计是多少',
  '按执行部门统计项目数量',
  '宜搭上今天有几笔开票登记',
  '宜搭按项目统计回款金额',
  '列出今年回款最多的项目',
]

const WELCOME: Msg = {
  role: 'assistant',
  text: '你好！我可以帮你两类问题：\n\n📊 **数据查询**：今年合同额合计、按部门统计项目数量、某季度新增项目等\n\n💬 **自由对话**：工作建议、制度解释、办公技巧、写作辅助等各类问题\n\n请问你想了解什么？',
}

export default function AiAssistantWidget() {
  const [open, setOpen] = useState(false)
  const [messages, setMessages] = useState<Msg[]>([WELCOME])
  // 用户手动展开过的消息索引（思考过程折叠区）
  const [expandedThinking, setExpandedThinking] = useState<Set<number>>(new Set())
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(false)
  const [status, setStatus] = useState<any>(null)
  const [reporting, setReporting] = useState(false)
  const listRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    api.assistantStatus().then(setStatus).catch(() => setStatus({ online: false }))
  }, [open])

  useEffect(() => {
    if (listRef.current) listRef.current.scrollTop = listRef.current.scrollHeight
  }, [messages, loading])

  const send = async (text?: string) => {
    const q = (text ?? input).trim()
    if (!q || loading) return
    setInput('')
    // 构建多轮对话历史（跳过欢迎语，仅传 user/assistant 的纯文本，最近 20 条）
    const history = messages
      .filter((m) => m.role === 'user' || m.role === 'assistant')
      .slice(-20)
      .map((m) => ({ role: m.role, content: m.text }))
    setMessages((prev) => [...prev, { role: 'user', text: q }])
    setLoading(true)

    // 先插入一条空的 assistant 占位消息，用于流式逐字渲染
    const placeholder: Msg = { role: 'assistant', text: '', thinking: '', question: q, meta: { source: 'llm_chat' } }
    setMessages((prev) => [...prev, placeholder])
    const patchLast = (patch: Partial<Msg> | ((prev: Msg) => Partial<Msg>)) => {
      setMessages((prev) => {
        const next = [...prev]
        const idx = next.length - 1
        if (idx < 0) return next
        const p = typeof patch === 'function' ? patch(next[idx]) : patch
        next[idx] = { ...next[idx], ...p }
        return next
      })
    }

    try {
      await api.assistantChatStream(q, history, (e) => {
        if (e.type === 'thinking') {
          patchLast((prev) => ({ thinking: (prev.thinking || '') + (e.delta || '') }))
        } else if (e.type === 'content') {
          patchLast((prev) => ({ text: (prev.text || '') + (e.delta || '') }))
        } else if (e.type === 'done') {
          patchLast((prev) => ({ meta: { source: prev.meta?.source || 'llm_chat', model: e.model } }))
        } else if (e.type === 'meta') {
          // 后端查到真实数据：记录行数，供界面提示
          patchLast(() => ({ dataRows: e.rows, meta: { source: e.source } }))
        } else if (e.type === 'error') {
          patchLast((prev) => ({ text: (prev.text || '') + `\n⚠️ ${e.message || '生成出错'}` }))
        }
      })
      // 若流式完全没有产出内容（模型异常），给出兜底提示
      setMessages((prev) => {
        const next = [...prev]
        const idx = next.length - 1
        if (next[idx] && !next[idx].text && !next[idx].thinking) {
          next[idx] = { ...next[idx], text: '没有获取到回复，请换一种问法或稍后重试。' }
        }
        return next
      })
    } catch (e: any) {
      patchLast((prev) => ({ text: e?.message || '查询失败，请稍后再试。' }))
    } finally {
      setLoading(false)
    }
  }

  const downloadReport = async (question?: string) => {
    if (!question) return
    setReporting(true)
    try {
      const blob = await api.assistantReport(question)
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `数据统计报告_${Date.now()}.docx`
      a.click()
      URL.revokeObjectURL(url)
      message.success('报告已生成')
    } catch (e: any) {
      message.error(e?.message || '报告生成失败')
    } finally {
      setReporting(false)
    }
  }

  const statusTag = useMemo(() => {
    if (!status) return <Tag>检测中</Tag>
    if (status.online && status.model_ready) {
      const modelName = status.resolved_model || status.model || ''
      return <Tag color="green">本地模型已就绪{modelName ? `（${modelName}）` : ''}</Tag>
    }
    if (status.online) return <Tag color="orange">已连接 Ollama（未找到模型）</Tag>
    return <Tag color="default">规则模式（Ollama 未连接）</Tag>
  }, [status])

  return (
    <>
      <Tooltip
        title="AI 数据检索"
        placement="left"
        getPopupContainer={(triggerNode) => triggerNode.parentElement || document.body}
      >
        <Badge dot={!open} offset={[-14, 6]}>
          <FloatButton
            type="primary"
            icon={<RobotOutlined />}
            onClick={() => setOpen(true)}
            style={{ right: 28, bottom: 100, width: 52, height: 52 }}
          />
        </Badge>
      </Tooltip>

      <Drawer
        title={<Space>智能数据检索{statusTag}</Space>}        placement="right"
        width={520}
        open={open}
        onClose={() => setOpen(false)}
        styles={{ body: { display: 'flex', flexDirection: 'column', padding: 0, background: '#f7f8fa' } }}
      >
        <div ref={listRef} style={{ flex: 1, overflowY: 'auto', padding: '12px 16px' }}>
          {messages.map((m, i) => (
            <div key={i} style={{ marginBottom: 14, textAlign: m.role === 'user' ? 'right' : 'left' }}>
              <div
                style={{
                  display: 'inline-block', maxWidth: '92%', padding: '8px 12px', borderRadius: 10,
                  background: m.role === 'user' ? '#1677ff' : '#fff',
                  color: m.role === 'user' ? '#fff' : 'rgba(0,0,0,0.88)',
                  boxShadow: m.role === 'user' ? 'none' : '0 1px 3px rgba(0,0,0,0.08)',
                  textAlign: 'left', whiteSpace: 'pre-wrap',
                }}
              >
                {m.text}
              </div>

              {m.dataRows != null && m.dataRows > 0 && (
                <div style={{ marginTop: 6 }}>
                  <Tag color="green" style={{ fontSize: 11 }}>📊 已查询真实数据库：{m.dataRows} 行</Tag>
                </div>
              )}

              {m.thinking && (() => {
                // 默认展开状态：思考中(m.text为空)自动展开；结果出现后自动折叠
                const manual = expandedThinking.has(i)
                const autoOpen = !m.text  // 结果未出 → 自动展开
                const open = manual ? !autoOpen : autoOpen
                const toggle = () => {
                  setExpandedThinking((prev) => {
                    const next = new Set(prev)
                    if (next.has(i)) next.delete(i)
                    else next.add(i)
                    return next
                  })
                }
                return (
                  <div style={{
                    marginTop: 6, fontSize: 12, color: 'rgba(0,0,0,0.55)',
                    background: '#f5f7fa', padding: '6px 10px', borderRadius: 6,
                    lineHeight: 1.6, borderLeft: '3px solid #d9d9d9',
                  }}>
                    <div
                      onClick={toggle}
                      style={{ cursor: 'pointer', userSelect: 'none', display: 'flex', alignItems: 'center', gap: 4 }}
                    >
                      <span style={{ fontSize: 11, fontWeight: 600 }}>
                        💭 推理过程{m.text ? '' : '（思考中…）'}
                      </span>
                      <span style={{ fontSize: 10, color: 'rgba(0,0,0,0.35)' }}>
                        {open ? '▲ 收起' : '▼ 展开查看'}
                      </span>
                    </div>
                    {open && (
                      <div style={{ marginTop: 4, whiteSpace: 'pre-wrap' }}>{m.thinking}</div>
                    )}
                  </div>
                )
              })()}

              {m.chart && m.chart.categories?.length > 0 && (
                <div style={{ background: '#fff', borderRadius: 10, padding: 8, marginTop: 8 }}>
                  <EChart option={buildOption(m.chart)} height={200} />
                  <Text type="secondary" style={{ fontSize: 11 }}>{m.chart.label}</Text>
                </div>
              )}

              {m.table && m.table.rows?.length > 0 && (
                <div style={{ background: '#fff', borderRadius: 10, padding: 8, marginTop: 8 }}>
                  <Table
                    size="small"
                    bordered
                    pagination={false}
                    rowKey={(_, idx) => String(idx)}
                    columns={m.table.columns.map((c) => ({
                      ...c,
                      ellipsis: true,
                      render: (v: any) => (typeof v === 'number' ? formatMoney(v) : (v ?? '-')),
                    }))}
                    dataSource={m.table.rows}
                    scroll={{ x: true, y: 220 }}
                  />
                </div>
              )}

              {m.hint && m.hint.length > 0 && (
                <div style={{ marginTop: 6 }}>
                  <Text type="secondary" style={{ fontSize: 12 }}>可以这样问：</Text>
                  <div>
                    {m.hint.map((h) => <Tag key={h} style={{ marginTop: 4 }}>{h}</Tag>)}
                  </div>
                </div>
              )}

              {m.role === 'assistant' && m.question && (m.table || m.chart) && (
                <div style={{ marginTop: 8 }}>
                  <Button size="small" icon={<FileWordOutlined />} loading={reporting}
                    onClick={() => downloadReport(m.question)}>
                    生成 Word 报告
                  </Button>
                </div>
              )}

              {m.meta?.source && (
                <div style={{ marginTop: 4 }}>
                  {/* 条件 chips 展示 */}
                  {m.meta.cond_chips && m.meta.cond_chips.length > 0 && (
                    <div style={{ marginBottom: 4 }}>
                      {m.meta.cond_chips.map((chip: string, idx: number) => (
                        <Tag key={idx} color="blue" style={{ marginBottom: 2, fontSize: 11 }}>
                          {chip}
                        </Tag>
                      ))}
                    </div>
                  )}
                  <Text type="secondary" style={{ fontSize: 11 }}>
                    {m.meta.source === 'llm' && `模型解析 · ${m.meta.model || ''}`}
                    {m.meta.source === 'react_agent' && `🤖 ReAct 多步报告 · ${m.meta.steps?.length || 0} 步查询`}
                    {m.meta.source === 'llm_chat' && '💬 自由对话'}
                    {m.meta.source === 'rule' && '规则解析（降级）'}
                    {m.meta.source === 'rule_fast' && '⚡ 规则快速解析'}
                    {m.meta.source === 'sql_direct' && 'SQL 直查询'}
                    {m.meta.degraded ? ' · 降级模式' : ''}
                    {m.meta.took_ms ? ` · ${(m.meta.took_ms / 1000).toFixed(1)}秒` : ''}
                  </Text>
                  {m.meta?.steps && m.meta.steps.length > 0 && (
                    <div style={{ marginTop: 4 }}>
                      {m.meta.steps.map((s: any, idx: number) => (
                        <Tag key={idx} style={{ marginBottom: 2 }}>
                          {idx + 1}. {s.purpose || s.sheet || '查询'}
                        </Tag>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          ))}

          {loading && (
            <div style={{ textAlign: 'left' }}>
              <div style={{ display: 'inline-block', background: '#fff', borderRadius: 10, padding: '8px 12px' }}>
                <Spin size="small" /> <Text type="secondary">正在理解并查询…</Text>
              </div>
            </div>
          )}

          {messages.length === 1 && (
            <div style={{ marginTop: 8 }}>
              <Paragraph type="secondary" style={{ fontSize: 12, marginBottom: 6 }}>试试这些问题：</Paragraph>
              {EXAMPLES.map((e) => (
                <Tag key={e} style={{ cursor: 'pointer', marginBottom: 6 }} onClick={() => send(e)}>{e}</Tag>
              ))}
            </div>
          )}

          {messages.length === 0 && <Empty description="暂无对话" />}
        </div>

        <div style={{ padding: 12, background: '#fff', borderTop: '1px solid #f0f0f0' }}>
          <Space.Compact style={{ width: '100%' }}>
            <Input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onPressEnter={() => send()}
              placeholder="例如：今年第二季度合同额是多少"
              maxLength={200}
              disabled={loading}
            />
            <Button type="primary" icon={<SendOutlined />} onClick={() => send()} loading={loading} />
            <Tooltip title="清空对话">
              <Button icon={<ClearOutlined />} onClick={() => setMessages([WELCOME])} />
            </Tooltip>
          </Space.Compact>
          <Text type="secondary" style={{ fontSize: 11 }}>
            仅查询本系统数据库，不联网、不外传数据；无法回答的问题会明确告知。
          </Text>
        </div>
      </Drawer>
    </>
  )
}
