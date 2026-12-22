import { Button, Card, Form, Input, Typography, message } from 'antd'
import { useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import { useAuth } from '../auth/AuthContext'

export default function ChangePasswordPage() {
  const { user, refresh } = useAuth()
  const navigate = useNavigate()

  const onFinish = async (values: any) => {
    try {
      await api.changePassword(values.old_password, values.new_password)
      message.success('密码已修改')
      await refresh()
      navigate('/workbook/projects', { replace: true })
    } catch (e: any) {
      message.error(e.message || '修改失败')
    }
  }

  return (
    <div className="login-bg">
      <Card className="login-card" bordered={false}>
        <Typography.Title level={3} style={{ textAlign: 'center' }}>修改密码</Typography.Title>
        {user?.must_change_password && (
          <Typography.Paragraph type="warning">首次登录必须修改初始密码后才能使用系统。</Typography.Paragraph>
        )}
        <Form layout="vertical" onFinish={onFinish} size="large">
          <Form.Item name="old_password" label="当前密码" rules={[{ required: true }]}>
            <Input.Password />
          </Form.Item>
          <Form.Item
            name="new_password" label="新密码"
            rules={[{ required: true, min: 8, message: '至少 8 位，包含字母和数字' }]}
          >
            <Input.Password />
          </Form.Item>
          <Form.Item
            name="confirm" label="确认新密码" dependencies={['new_password']}
            rules={[
              { required: true },
              ({ getFieldValue }) => ({
                validator(_, value) {
                  if (!value || getFieldValue('new_password') === value) return Promise.resolve()
                  return Promise.reject(new Error('两次密码不一致'))
                },
              }),
            ]}
          >
            <Input.Password />
          </Form.Item>
          <Button type="primary" htmlType="submit" block>保存</Button>
        </Form>
      </Card>
    </div>
  )
}
