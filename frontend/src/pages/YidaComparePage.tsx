import { useEffect, useMemo, useState } from 'react'
import {
  Alert, Button, Card, Col, Collapse, Descriptions, Empty, Form, Input, Row, Select,
  Space, Spin, Statistic, Table, Tabs, Tag, Typography, message,
} from 'antd'
import {
  ApiOutlined, CloudSyncOutlined, DownloadOutlined, ExperimentOutlined, SafetyCertificateOutlined,
} from '@ant-design/icons'
import { api } from '../api/client'

const { Text, Paragraph } = Typography

type SetInfo = {
  key: string
  title: string
  form_name: string
  form_uuid: string
  sheet: string
  mode: string
  mappings: { label: string; yida_field: string; local_field: string }[]
  yida_fields: number
}

const SHEET_LABEL: Record<string, string> = {
  projects: '项目统计总表',
  fb: 'FB-技术服务统计',
  multi: '多子项合同统计表',
}

function download(name: string, content: string, type = 'application/json') {
  const blob = new Blob([content], { type: `${type};charset=utf-8` })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  a.click()
  URL.revokeObjectURL(url)
}

function toCsv(report: any): string {
  const lines: string[] = []
  lines.push('类别,项目编号,项目名称,字段,宜搭值,本地值,差值,说明')
  for (const d of report.field_diffs || []) {
    lines.push([`差异-${d.type || ''}`, d.key, d.name, d.field, d.yida_value, d.local_value,
      d.delta ?? '', d.detail || ''].map((v) => `"${String(v ?? '').replace(/"/g, '""')}"`).join(','))
  }
  for (const d of report.only_yida || []) {
    lines.push(['仅宜搭存在', d.key, d.name, '', '', '', '', d.detail || ''].map((v) => `"${String(v ?? '').replace(/"/g, '""')}"`).join(','))
  }
  for (const d of report.only_local || []) {
    lines.push(['仅本地存在', d.key, d.name, '', '', '', '', d.detail || ''].map((v) => `"${String(v ?? '').replace(/"/g, '""')}"`).join(','))
  }
  return '\ufeff' + lines.join('\r\n')
}

export default function YidaComparePage() {
  const [overview, setOverview] = useState<any>(null)
  const [loadingOverview, setLoadingOverview] = useState(true)
  const [setKey, setSetKey] = useState<string>('projects_inherit')
  const [running, setRunning] = useState(false)
  const [testing, setTesting] = useState(false)
  const [report, setReport] = useState<any>(null)
  const [config, setConfig] = useState<any>(null)
  const [savingConfig, setSavingConfig] = useState(false)
  const [form] = Form.useForm()

  const loadOverview = async () => {
    setLoadingOverview(true)
    try {
      const data = await api.yidaOverview()
      setOverview(data)
      if (data?.is_admin) {
        const cfg = await api.yidaConfig()
        setConfig(cfg)
        form.setFieldsValue({
          app_key: cfg.app_key, app_secret: cfg.app_secret, app_type: cfg.app_type,
          system_token: cfg.system_token, user_id: cfg.user_id, corp_id: cfg.corp_id,
        })
      }
    } catch (e: any) {
      message.error(e.message || '加载宜搭配置失败')
    } finally {
      setLoadingOverview(false)
    }
  }

  useEffect(() => { loadOverview() }, [])

  const currentSet: SetInfo | undefined = useMemo(
    () => (overview?.sets || []).find((s: SetInfo) => s.key === setKey),
    [overview, setKey],
  )

  const runCompare = async () => {
    setRunning(true)
    setReport(null)
    try {
      const data = await api.yidaCompare(setKey)
      setReport(data)
      message.success('比对完成')
    } catch (e: any) {
      message.error(e.message || '比对失败')
    } finally {
      setRunning(false)
    }
  }

  const testConnection = async () => {
    setTesting(true)
    try {
      const r = await api.yidaTest()
      message.success(`连通正常：${r.form} 共 ${r.reported_total ?? '-'} 条，示例「${r.sample_title || '-'}」`)
    } catch (e: any) {
      message.error(e.message || '连通性测试失败')
    } finally {
      setTesting(false)
    }
  }

  const saveConfig = async () => {
    const values = await form.validateFields()
    setSavingConfig(true)
    try {
      await api.yidaSaveConfig(values)
      message.success('已保存')
      await loadOverview()
    } catch (e: any) {
      message.error(e.message || '保存失败')
    } finally {
      setSavingConfig(false)
    }
  }

  const summary = report?.summary || {}
  const conclusions = useMemo(() => {
    if (!report) return []
    const out: { type: 'success' | 'warning' | 'info'; text: string }[] = []
    if (!summary.diff_cells && !summary.only_yida && !summary.only_local) {
      out.push({ type: 'success', text: '两侧数据完全一致，未发现差异。' })
      return out
    }
    if (summary.only_yida) {
      out.push({
        type: 'warning',
        text: `宜搭有 ${summary.only_yida} 个项目在本地台账中不存在，通常是宜搭已登记但尚未导入本地，或项目编号规则不一致。建议核实后按编号补录。`,
      })
    }
    if (summary.only_local) {
      out.push({
        type: 'info',
        text: `本地有 ${summary.only_local} 个项目在宜搭中无对应记录。若为宜搭上线前的历史项目属正常；否则需检查宜搭是否漏登记。`,
      })
    }
    if (summary.diff_cells) {
      out.push({
        type: 'warning',
        text: `${summary.diff_cells} 个字段值不一致（一致率 ${summary.consistency ?? '-'}%）。常见原因：宜搭改动未同步、汇总口径不同（本地按开票/回款明细汇总，宜搭存的是登记时快照）、或金额单位/精度差异。建议以差异明细逐条核对，人工确认后确定以哪一侧为准。`,
      })
    }
    return out
  }, [report, summary])

  const diffColumns = [
    { title: '项目编号', dataIndex: 'key', width: 110 },
    { title: '项目名称', dataIndex: 'name', ellipsis: true },
    { title: '字段', dataIndex: 'field', width: 120 },
    { title: '宜搭值', dataIndex: 'yida_value', width: 130, render: (v: any) => <Text type="success">{String(v ?? '')}</Text> },
    { title: '本地值', dataIndex: 'local_value', width: 130, render: (v: any) => <Text type="danger">{String(v ?? '')}</Text> },
    { title: '差值', dataIndex: 'delta', width: 110, render: (v: any) => (v === null || v === undefined ? '-' : String(v)) },
    { title: '类型', dataIndex: 'type', width: 110, render: (v: string) => <Tag>{v}</Tag> },
  ]

  const onlyColumns = (source: string) => [
    { title: '项目编号', dataIndex: 'key', width: 110 },
    { title: '项目名称', dataIndex: 'name', ellipsis: true },
    ...(source === 'yida' ? [{ title: '说明', dataIndex: 'detail', width: 200, render: (v: any) => v || '-' }] : []),
  ]

  return (
    <div className="dashboard">
      <div className="panel">
        <div className="panel-title">
          <span>宜搭数据比对</span>
          <Tag color="blue">只读拉取 · 不修改任何一侧数据</Tag>
        </div>
        <Paragraph type="secondary" style={{ marginTop: -4 }}>
          以本系统数据库为基准，实时查询钉钉宜搭表单数据，做完整性、一致性校验与差异识别。比对过程仅执行查询，
          不写入宜搭、不修改本地数据库，结果仅在内存中计算并展示。
        </Paragraph>

        <Spin spinning={loadingOverview}>
          <Row gutter={16}>
            <Col span={5}>
              <Card size="small">
                <Statistic
                  title="宜搭连接状态"
                  value={overview?.configured ? '已配置' : '未配置'}
                  valueStyle={{ color: overview?.configured ? '#52c41a' : '#cf1322' }}
                  prefix={<ApiOutlined />}
                />
              </Card>
            </Col>
            <Col span={5}>
              <Card size="small">
                <Statistic title="项目统计总表" value={overview?.local_counts?.projects ?? '-'} suffix="条" />
              </Card>
            </Col>
            <Col span={5}>
              <Card size="small">
                <Statistic title="FB-技术服务统计" value={overview?.local_counts?.fb ?? '-'} suffix="条" />
              </Card>
            </Col>
            <Col span={5}>
              <Card size="small">
                <Statistic title="多子项合同统计表" value={overview?.local_counts?.multi ?? '-'} suffix="条" />
              </Card>
            </Col>
            <Col span={4}>
              <Card size="small">
                <Statistic title="已解析宜搭表单" value={overview?.yida?.schema_forms ?? '-'} suffix="个" />
              </Card>
            </Col>
          </Row>

          {overview?.is_admin && (
            <Collapse
              style={{ marginTop: 16 }}
              items={[{
                key: 'cfg',
                label: <Space><SafetyCertificateOutlined />宜搭应用凭据（仅管理员可见）</Space>,
                children: (
                  <Form form={form} layout="vertical">
                    <Row gutter={16}>
                      <Col span={8}><Form.Item label="AppKey" name="app_key"><Input placeholder="钉钉企业内部应用 AppKey" /></Form.Item></Col>
                      <Col span={8}><Form.Item label="AppSecret" name="app_secret"><Input.Password placeholder="留空或保持掩码表示不修改" /></Form.Item></Col>
                      <Col span={8}><Form.Item label="宜搭应用编码 appType" name="app_type"><Input placeholder="APP_xxxx" /></Form.Item></Col>
                      <Col span={8}><Form.Item label="宜搭应用密钥 systemToken" name="system_token"><Input.Password placeholder="留空或保持掩码表示不修改" /></Form.Item></Col>
                      <Col span={8}><Form.Item label="操作人 userId" name="user_id"><Input placeholder="宜搭应用管理员 userId" /></Form.Item></Col>
                      <Col span={8}><Form.Item label="企业 CorpId" name="corp_id"><Input placeholder="dingxxxxxxxx" /></Form.Item></Col>
                    </Row>
                    <Space>
                      <Button type="primary" loading={savingConfig} onClick={saveConfig}>保存凭据</Button>
                      <Button icon={<ExperimentOutlined />} loading={testing} onClick={testConnection}>测试连通性</Button>
                      <Text type="secondary">凭据保存在本系统数据库 settings 表中，接口返回时对密钥做掩码处理。</Text>
                    </Space>
                  </Form>
                ),
              }]}
            />
          )}

          <div style={{ marginTop: 16, display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'center' }}>
            <Select
              style={{ width: 460 }}
              value={setKey}
              onChange={(v) => { setSetKey(v); setReport(null) }}
              options={(overview?.sets || []).map((s: SetInfo) => ({ value: s.key, label: s.title }))}
            />
            <Button type="primary" icon={<CloudSyncOutlined />} loading={running} onClick={runCompare}
              disabled={!overview?.configured}>
              开始比对
            </Button>
            {!overview?.configured && <Text type="danger">请先由管理员配置宜搭凭据</Text>}
          </div>

          {currentSet && (
            <Descriptions size="small" column={3} style={{ marginTop: 12 }}
              items={[
                { key: '1', label: '宜搭表单', children: `${currentSet.form_name}` },
                { key: '2', label: '本地数据表', children: SHEET_LABEL[currentSet.sheet] || currentSet.sheet },
                { key: '3', label: '比对方式', children: currentSet.mode === 'field' ? '按项目编号逐字段比对' : '按项目编号汇总金额比对' },
              ]}
            />
          )}

          {currentSet && (
            <Table
              style={{ marginTop: 8 }}
              size="small"
              pagination={false}
              columns={[
                { title: '字段', dataIndex: 'label', width: 160 },
                { title: '宜搭字段 ID', dataIndex: 'yida_field' },
                { title: '本地字段', dataIndex: 'local_field', width: 140 },
              ]}
              dataSource={currentSet.mappings.map((m, i) => ({ ...m, key: i }))}
            />
          )}
        </Spin>
      </div>

      {running && (
        <div className="panel" style={{ textAlign: 'center', padding: 40 }}>
          <Spin tip="正在拉取宜搭数据并比对，请稍候（数据量较大时约需 10-30 秒）" size="large"><div style={{ height: 60 }} /></Spin>
        </div>
      )}

      {report && (
        <>
          <div className="panel">
            <div className="panel-title">
              <span>比对结果 · {report.title}</span>
              <Space>
                <Button size="small" icon={<DownloadOutlined />}
                  onClick={() => download(`宜搭比对_${report.set_key}_${Date.now()}.json`, JSON.stringify(report, null, 2))}>
                  导出 JSON
                </Button>
                <Button size="small" icon={<DownloadOutlined />}
                  onClick={() => download(`宜搭比对_${report.set_key}_${Date.now()}.csv`, toCsv(report), 'text/csv')}>
                  导出 CSV
                </Button>
              </Space>
            </div>
            <Row gutter={16}>
              <Col span={4}><Card size="small"><Statistic title="一致率" value={summary.consistency ?? '-'} suffix="%" valueStyle={{ color: (summary.consistency ?? 0) >= 99 ? '#52c41a' : '#faad14' }} /></Card></Col>
              <Col span={4}><Card size="small"><Statistic title="完整性(编号匹配率)" value={summary.completeness ?? '-'} suffix="%" /></Card></Col>
              <Col span={4}><Card size="small"><Statistic title="匹配项目" value={summary.matched_keys ?? 0} /></Card></Col>
              <Col span={4}><Card size="small"><Statistic title="仅宜搭存在" value={summary.only_yida ?? 0} valueStyle={{ color: '#faad14' }} /></Card></Col>
              <Col span={4}><Card size="small"><Statistic title="仅本地存在" value={summary.only_local ?? 0} /></Card></Col>
              <Col span={4}><Card size="small"><Statistic title="字段差异" value={summary.diff_cells ?? 0} valueStyle={{ color: '#cf1322' }} /></Card></Col>
            </Row>

            <Descriptions size="small" column={2} style={{ marginTop: 16 }} title="数据源信息"
              items={[
                { key: '1', label: '宜搭实例数', children: `${report.yida.total_instances}（接口上报 ${report.yida.reported_total ?? '-'}）${report.yida.truncated ? ' · 已截断' : ''}` },
                { key: '2', label: '宜搭最近修改', children: report.yida.latest_modified || '-' },
                { key: '3', label: '本地记录数', children: `${report.local.total_rows}` },
                { key: '4', label: '本地最近更新', children: report.local.latest_updated || '-' },
                { key: '5', label: '宜搭更新方式', children: report.yida.update_frequency },
                { key: '6', label: '本地更新方式', children: report.local.update_frequency },
                { key: '7', label: '比对耗时', children: `${report.duration_ms} ms` },
                { key: '8', label: '生成时间', children: report.generated_at },
              ]}
            />

            <div style={{ marginTop: 16 }}>
              {conclusions.map((c, i) => (
                <Alert key={i} type={c.type} showIcon style={{ marginBottom: 8 }} message={c.text} />
              ))}
            </div>
          </div>

          <div className="panel">
            <div className="panel-title">
              <span>差异明细</span>
              <Text type="secondary">最多展示 500 条，完整数据请导出</Text>
            </div>
            <Tabs
              items={[
                {
                  key: 'diff', label: `字段/金额差异 (${report.field_diffs.length})`,
                  children: <Table size="small" rowKey={(r: any, i) => `${r.key}-${r.field}-${i}`}
                    columns={diffColumns as any} dataSource={report.field_diffs}
                    pagination={{ pageSize: 20, showSizeChanger: true }}
                    locale={{ emptyText: <Empty description="无差异" /> }} />,
                },
                {
                  key: 'onlyYida', label: `仅宜搭存在 (${report.only_yida.length})`,
                  children: <Table size="small" rowKey={(r: any, i) => `y-${r.key}-${i}`}
                    columns={onlyColumns('yida') as any} dataSource={report.only_yida}
                    pagination={{ pageSize: 20 }} />,
                },
                {
                  key: 'onlyLocal', label: `仅本地存在 (${report.only_local.length})`,
                  children: <Table size="small" rowKey={(r: any, i) => `l-${r.key}-${i}`}
                    columns={onlyColumns('local') as any} dataSource={report.only_local}
                    pagination={{ pageSize: 20 }} />,
                },
              ]}
            />
          </div>
        </>
      )}
    </div>
  )
}
