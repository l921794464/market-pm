import { useEffect, useState } from 'react'
import {
  Button, Form, Input, Modal, Select, Space, Switch, Table, Tag, message,
} from 'antd'
import { PlusOutlined } from '@ant-design/icons'
import { api } from '../api/client'

export default function UsersPage() {
  const [items, setItems] = useState<any[]>([])
  const [loading, setLoading] = useState(false)
  const [createOpen, setCreateOpen] = useState(false)
  const [edit, setEdit] = useState<any>(null)
  const [form] = Form.useForm()
  const [editForm] = Form.useForm()

  const load = () => {
    setLoading(true)
    api.users().then(setItems).catch((e) => message.error(e.message)).finally(() => setLoading(false))
  }
  useEffect(() => { load() }, [])

  const create = async () => {
    const v = await form.validateFields()
    await api.createUser(v)
    message.success('账号已创建，初始密码需首次登录后修改')
    setCreateOpen(false)
    form.resetFields()
    load()
  }

  const save = async () => {
    const v = await editForm.validateFields()
    await api.updateUser(edit.id, v)
    message.success('已保存')
    setEdit(null)
    load()
  }

  return (
    <div className="dashboard">
      <div className="panel">
        <div className="panel-title">
          <span>账号管理</span>
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>新增账号</Button>
        </div>
        <Table
          size="small" bordered rowKey="id" loading={loading} dataSource={items} pagination={false}
          columns={[
            { title: '账号', dataIndex: 'username', width: 140 },
            { title: '姓名', dataIndex: 'display_name', width: 140 },
            { title: '角色', dataIndex: 'role', width: 110, render: (v: string) => <Tag color={v === 'admin' ? 'blue' : 'default'}>{v === 'admin' ? '管理员' : '普通用户'}</Tag> },
            { title: '状态', dataIndex: 'is_active', width: 90, render: (v: boolean) => v ? <Tag color="green">启用</Tag> : <Tag color="red">停用</Tag> },
            { title: '需改密', dataIndex: 'must_change_password', width: 90, render: (v: boolean) => v ? <Tag color="orange">是</Tag> : '否' },
            { title: '最后登录', dataIndex: 'last_login_at', width: 170 },
            {
              title: '操作', key: 'op', width: 120,
              render: (_: any, r: any) => (
                <Button size="small" type="link" onClick={() => {
                  setEdit(r)
                  editForm.setFieldsValue({ display_name: r.display_name, role: r.role, is_active: r.is_active, password: '' })
                }}>编辑</Button>
              ),
            },
          ]}
        />
      </div>

      <Modal title="新增账号" open={createOpen} onCancel={() => setCreateOpen(false)} onOk={create} okText="创建">
        <Form form={form} layout="vertical" initialValues={{ role: 'user' }}>
          <Form.Item name="username" label="登录账号" rules={[{ required: true }]}><Input /></Form.Item>
          <Form.Item name="display_name" label="姓名" rules={[{ required: true }]}><Input /></Form.Item>
          <Form.Item name="password" label="初始密码" rules={[{ required: true, min: 8, message: '至少 8 位' }]}><Input.Password /></Form.Item>
          <Form.Item name="role" label="角色">
            <Select options={[{ value: 'user', label: '普通用户' }, { value: 'admin', label: '管理员' }]} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal title={`编辑账号：${edit?.username || ''}`} open={!!edit} onCancel={() => setEdit(null)} onOk={save} okText="保存">
        <Form form={editForm} layout="vertical">
          <Form.Item name="display_name" label="姓名"><Input /></Form.Item>
          <Form.Item name="role" label="角色">
            <Select options={[{ value: 'user', label: '普通用户' }, { value: 'admin', label: '管理员' }]} />
          </Form.Item>
          <Form.Item name="is_active" label="启用" valuePropName="checked"><Switch /></Form.Item>
          <Form.Item name="password" label="重置密码（留空不修改）" extra="重置后该用户下次登录需修改密码">
            <Input.Password placeholder="至少 8 位" />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  )
}
