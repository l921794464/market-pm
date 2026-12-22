import { useEffect } from 'react'
import {
  Alert, Button, Divider, Form, Input, InputNumber, Space, Switch, Typography, message,
} from 'antd'
import { CloudDownloadOutlined, SaveOutlined } from '@ant-design/icons'
import { api } from '../api/client'

export default function SettingsPage() {
  const [form] = Form.useForm()

  const load = () => {
    api.settings().then((s) => {
      form.setFieldsValue({
        ...s,
        backup_enabled: s.backup_enabled === '1',
        retention_days: Number(s.retention_days),
        max_backups: Number(s.max_backups),
      })
    }).catch((e) => message.error(e.message))
  }
  useEffect(load, [])

  const save = async () => {
    const v = await form.validateFields()
    const values: Record<string, string> = {}
    Object.entries(v).forEach(([k, val]) => {
      values[k] = typeof val === 'boolean' ? (val ? '1' : '0') : String(val ?? '')
    })
    await api.saveSettings(values)
    message.success('设置已保存')
    load()
  }

  return (
    <div className="dashboard">
      <div className="panel">
        <div className="panel-title"><span>系统设置</span></div>
        <Form form={form} layout="vertical" style={{ maxWidth: 760 }}>
          {/* 基础配置 */}
          <Typography.Title level={5} style={{ marginTop: 0 }}>基础配置</Typography.Title>
          <Form.Item name="system_name" label="系统名称"><Input /></Form.Item>
          <Form.Item name="unc_root" label="项目资料 UNC 根目录" extra="用于推导项目资料路径，并生成导出文件中的超链接公式">
            <Input />
          </Form.Item>
          <Form.Item name="allowed_roots" label="允许打开的根目录" extra="每行一个；后端只允许打开这些目录下的路径，防止任意路径访问">
            <Input.TextArea rows={3} />
          </Form.Item>
          <Form.Item name="assistant_vbs_path" label="客户端助手 VBS 共享路径" extra="可选；用于说明客户端助手部署位置">
            <Input />
          </Form.Item>

          {/* 备份基础配置（保留）；备份文件列表/还原/立即备份已迁移至"导入导出"页 */}
          <Divider orientation="left" orientationMargin={0}>
            <Typography.Text strong>备份基础配置</Typography.Text>
          </Divider>
          <Space wrap size={16} align="start">
            <Form.Item name="backup_enabled" label="启用定时备份" valuePropName="checked"><Switch /></Form.Item>
            <Form.Item name="backup_time" label="每日执行时间" rules={[{ pattern: /^\d{1,2}:\d{2}$/, message: '格式 HH:mm' }]}>
              <Input style={{ width: 90 }} placeholder="02:30" />
            </Form.Item>
            <Form.Item name="retention_days" label="保留天数"><InputNumber min={1} max={3650} /></Form.Item>
            <Form.Item name="max_backups" label="最大份数"><InputNumber min={1} max={1000} /></Form.Item>
            <Form.Item name="backup_dir" label="备份目录" style={{ minWidth: 320 }}><Input /></Form.Item>
          </Space>
          <Alert
            type="info" showIcon style={{ marginBottom: 12 }}
            message="备份文件查看、立即备份、备份还原等操作请前往「导入导出」页面。"
          />

          <Alert
            type="info" showIcon style={{ marginBottom: 12 }}
            message="局域网访问提示"
            description="服务器需放行 TCP 8000 端口；如需修改端口，请设置环境变量 MPS_PORT。"
          />
          <Space>
            <Button type="primary" icon={<SaveOutlined />} onClick={save}>保存设置</Button>
            <Button icon={<CloudDownloadOutlined />} href={api.assistantUrl()}>下载客户端打开助手</Button>
          </Space>
        </Form>
      </div>
    </div>
  )
}
