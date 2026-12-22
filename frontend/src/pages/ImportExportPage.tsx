import { useEffect, useState } from 'react'
import {
  Alert, Button, Card, Col, Descriptions, Divider, Empty, Modal, Radio, Row, Space, Statistic,
  Table, Tag, Typography, Upload, message, Input,
} from 'antd'
import {
  DownloadOutlined, InboxOutlined, ReloadOutlined, UploadOutlined,
  CloudUploadOutlined, RollbackOutlined, DeleteOutlined,
} from '@ant-design/icons'
import { api } from '../api/client'

export default function ImportExportPage() {
  const [file, setFile] = useState<File | null>(null)
  const [analyzing, setAnalyzing] = useState(false)
  const [summary, setSummary] = useState<any>(null)
  const [mode, setMode] = useState('merge')
  const [conflict, setConflict] = useState('overwrite')
  const [result, setResult] = useState<any>(null)
  const [running, setRunning] = useState(false)

  // ====== 备份管理（从系统设置迁移） ======
  const [backups, setBackups] = useState<any[]>([])
  const [restoring, setRestoring] = useState(false)
  const [restoreTarget, setRestoreTarget] = useState<any>(null)
  const [password, setPassword] = useState('')

  const loadBackups = () => {
    api.backups().then(setBackups).catch(() => null)
  }
  useEffect(() => { loadBackups() }, [])

  const runBackup = async () => {
    try {
      const r = await api.runBackup()
      message.success(`备份完成：${r.filename}`)
      loadBackups()
    } catch (e: any) {
      message.error(e.message || '备份失败')
    }
  }

  const restore = async () => {
    if (!restoreTarget) return
    try {
      setRestoring(true)
      await api.restoreBackup(restoreTarget.id, password)
      message.success('恢复完成，请重新登录')
      setTimeout(() => { location.href = '/login' }, 800)
    } catch (e: any) {
      message.error(e.message || '恢复失败')
      setRestoring(false)
    }
  }

  const analyze = async () => {
    if (!file) return message.warning('请先选择文件')
    setAnalyzing(true)
    setSummary(null)
    setResult(null)
    try {
      const s = await api.analyzeImport(file)
      setSummary(s)
      message.success('校验完成')
    } catch (e: any) {
      message.error(e.message || '校验失败')
    } finally {
      setAnalyzing(false)
    }
  }

  const execute = () => {
    const run = async () => {
      setRunning(true)
      try {
        const r = await api.executeImport(summary.job_id, mode, conflict)
        setResult(r)
        message.success('导入完成')
      } catch (e: any) {
        message.error(e.message || '导入失败')
      } finally {
        setRunning(false)
      }
    }
    if (mode === 'replace') {
      Modal.confirm({
        title: '确认全量替换',
        content: '替换模式下，文件中出现的工作表将先清空再导入。系统会在执行前自动备份当前数据库，是否继续？',
        okText: '确认替换', okButtonProps: { danger: true }, onOk: run,
      })
    } else {
      run()
    }
  }

  return (
    <div className="dashboard">
      <div className="panel">
        <div className="panel-title"><span>Excel 导入</span><Tag color="blue">结构/格式/公式与现有台账一致</Tag></div>
        <Row gutter={16}>
          <Col span={10}>
            <Upload.Dragger
              accept=".xlsx" maxCount={1} beforeUpload={(f) => { setFile(f); setSummary(null); setResult(null); return false }}
              onRemove={() => { setFile(null); setSummary(null); setResult(null) }}
            >
              <p className="ant-upload-drag-icon"><InboxOutlined /></p>
              <p className="ant-upload-text">点击或拖拽 .xlsx 文件到此处</p>
              <p className="ant-upload-hint">支持项目统计总表、FB-技术服务统计、多子项合同统计表；导入前会进行数据校验与冲突提示。</p>
            </Upload.Dragger>
            <Space style={{ marginTop: 12 }}>
              <Button type="primary" icon={<UploadOutlined />} loading={analyzing} onClick={analyze} disabled={!file}>
                校验并预览
              </Button>
              {file && <Typography.Text type="secondary">{file.name}</Typography.Text>}
            </Space>
          </Col>
          <Col span={14}>
            {!summary ? (
              <Empty description="上传文件后点击“校验并预览”，查看每个工作表的导入统计与错误明细" />
            ) : (
              <div>
                <Row gutter={[10, 10]}>
                  {Object.entries(summary.sheets || {}).map(([key, s]: any) => (
                    s.present ? (
                      <Col span={8} key={key}>
                        <Card size="small" title={s.title || key}>
                          <Statistic title="数据行" value={s.total} />
                          <div style={{ marginTop: 6, fontSize: 12 }}>
                            <Tag color="green">新增 {s.new}</Tag>
                            <Tag color="blue">更新 {s.update}</Tag>
                            <Tag>批注 {s.comments}</Tag>
                          </div>
                        </Card>
                      </Col>
                    ) : (
                      <Col span={8} key={key}><Card size="small"><Typography.Text type="secondary">{key}：文件中缺失，将保留现有数据</Typography.Text></Card></Col>
                    )
                  ))}
                </Row>
                <Descriptions size="small" column={3} style={{ marginTop: 12 }}>
                  <Descriptions.Item label="错误">{summary.error_count}</Descriptions.Item>
                  <Descriptions.Item label="警告">{summary.warning_count || 0}</Descriptions.Item>
                  <Descriptions.Item label="文件">{summary.file}</Descriptions.Item>
                </Descriptions>
                {(summary.error_count > 0) && (
                  <Alert
                    type="error" showIcon style={{ marginTop: 8 }}
                    message={`存在 ${summary.error_count} 条数据错误，默认会阻断导入，请下载错误明细修正后重新上传。`}
                    action={<a href={api.importErrorsUrl(summary.job_id)}>下载错误明细</a>}
                  />
                )}
                <Divider style={{ margin: '12px 0' }} />
                <Space direction="vertical">
                  <div>
                    <Typography.Text strong>导入模式：</Typography.Text>
                    <Radio.Group value={mode} onChange={(e) => setMode(e.target.value)} style={{ marginLeft: 8 }}>
                      <Radio.Button value="merge">增量合并</Radio.Button>
                      <Radio.Button value="replace">全量替换</Radio.Button>
                    </Radio.Group>
                  </div>
                  <div>
                    <Typography.Text strong>已存在记录：</Typography.Text>
                    <Radio.Group value={conflict} onChange={(e) => setConflict(e.target.value)} style={{ marginLeft: 8 }} disabled={mode === 'replace'}>
                      <Radio.Button value="overwrite">覆盖</Radio.Button>
                      <Radio.Button value="skip">跳过</Radio.Button>
                    </Radio.Group>
                  </div>
                  <Button type="primary" danger={mode === 'replace'} loading={running} onClick={execute}>
                    执行导入（自动备份）
                  </Button>
                </Space>
              </div>
            )}
          </Col>
        </Row>
        {result && (
          <div style={{ marginTop: 14 }}>
            <Alert type="success" showIcon message="导入完成" description={`执行前备份：${result.backup || '-'}`} />
            <Table
              style={{ marginTop: 8 }} size="small" pagination={false}
              dataSource={Object.entries(result.sheets || {}).map(([k, v]: any) => ({ key: k, sheet: k, ...v }))}
              columns={[
                { title: '工作表', dataIndex: 'sheet' },
                { title: '新增', dataIndex: 'inserted' },
                { title: '更新', dataIndex: 'updated' },
                { title: '跳过', dataIndex: 'skipped' },
                { title: '删除', dataIndex: 'deleted' },
              ]}
            />
          </div>
        )}
      </div>

      <div className="panel">
        <div className="panel-title"><span>Excel 导出</span></div>
        <Typography.Paragraph type="secondary">
          导出完整工作簿：包含 5 个工作表、原表表头样式、列宽、数字格式、内置公式、条件格式、数据验证以及全部单元格批注；打开后 Excel 会自动重算。
        </Typography.Paragraph>
        <Space>
          <Button type="primary" icon={<DownloadOutlined />} href={api.exportUrl()}>导出完整工作簿</Button>
          <Typography.Text type="secondary">导出文件名自动带时间戳</Typography.Text>
        </Space>
      </div>

      {/* ====== 备份管理（迁移自系统设置） ====== */}
      <div className="panel">
        <div className="panel-title">
          <span>备份管理</span>
          <Tag color="orange">查看 / 立即备份 / 还原 / 删除</Tag>
        </div>
        <Alert
          type="info" showIcon style={{ marginBottom: 12 }}
          message="备份基础规则（启用定时备份、每日执行时间、保留天数、最大份数、备份目录）请前往「系统设置」页面调整。"
        />
        <Space style={{ marginBottom: 12 }}>
          <Button type="primary" icon={<CloudUploadOutlined />} onClick={runBackup}>立即备份</Button>
          <Button icon={<ReloadOutlined />} onClick={loadBackups}>刷新列表</Button>
          <Typography.Text type="secondary">超过保留天数或最大份数的历史备份会被自动清理</Typography.Text>
        </Space>
        <Table
          size="small" bordered rowKey="id" dataSource={backups} pagination={{ pageSize: 10 }}
          columns={[
            { title: '文件名', dataIndex: 'filename', ellipsis: true },
            { title: '类型', dataIndex: 'kind', width: 110, render: (v: string) => <Tag>{v}</Tag> },
            { title: '大小', dataIndex: 'size_bytes', width: 110, render: (v: number) => `${(v / 1024 / 1024).toFixed(2)} MB` },
            { title: '时间', dataIndex: 'created_at', width: 170 },
            {
              title: '操作', key: 'op', width: 180,
              render: (_: any, r: any) => (
                <Space>
                  <Button size="small" icon={<RollbackOutlined />} onClick={() => { setRestoreTarget(r); setPassword('') }}>恢复</Button>
                  <Button size="small" danger icon={<DeleteOutlined />} onClick={() => {
                    Modal.confirm({
                      title: '删除备份', content: `确定删除 ${r.filename}？`, okButtonProps: { danger: true },
                      onOk: async () => { await api.deleteBackup(r.id); loadBackups(); message.success('已删除') },
                    })
                  }}>删除</Button>
                </Space>
              ),
            },
          ]}
        />
      </div>

      <Modal
        title={`恢复数据库：${restoreTarget?.filename || ''}`} open={!!restoreTarget}
        onCancel={() => setRestoreTarget(null)} onOk={restore} okText="确认恢复" okButtonProps={{ danger: true }}
        confirmLoading={restoring}
      >
        <Alert type="warning" showIcon style={{ marginBottom: 10 }}
          message="恢复会覆盖当前数据库并回到备份时点，系统会先自动备份当前数据。" />
        <Typography.Paragraph>请输入当前管理员密码确认：</Typography.Paragraph>
        <Input.Password value={password} onChange={(e) => setPassword(e.target.value)} />
      </Modal>
    </div>
  )
}
