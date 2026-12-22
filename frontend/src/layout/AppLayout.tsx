import { useEffect, useState } from 'react'
import { Layout, Menu, Dropdown, Avatar, Typography, Space, Tag } from 'antd'
import {
  BarChartOutlined, CloudUploadOutlined, DatabaseOutlined, DiffOutlined, FileSearchOutlined,
  SettingOutlined, TeamOutlined, UserOutlined, LogoutOutlined, KeyOutlined,
  ProfileOutlined,
} from '@ant-design/icons'
import { Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'
import WorkbookPage from '../pages/WorkbookPage'
import DashboardPage from '../pages/DashboardPage'
import ImportExportPage from '../pages/ImportExportPage'
import YidaComparePage from '../pages/YidaComparePage'
import AuditLogsPage from '../pages/AuditLogsPage'
import UsersPage from '../pages/UsersPage'
import SettingsPage from '../pages/SettingsPage'
import AiAssistantWidget from '../components/AiAssistantWidget'

const { Header, Sider, Content } = Layout

function AdminOnly({ children }: { children: React.ReactNode }) {
  const { user } = useAuth()
  if (user?.role !== 'admin') return <Navigate to="/workbook/projects" replace />
  return <>{children}</>
}

export default function AppLayout() {
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [collapsed, setCollapsed] = useState(false)

  useEffect(() => {
    document.title = '市场部项目信息管理系统'
  }, [])

  const items = [
    { key: '/workbook/projects', icon: <DatabaseOutlined />, label: '承接项目总表' },
    { key: '/workbook/fb', icon: <ProfileOutlined />, label: 'FB-技术服务统计' },
    { key: '/dashboard', icon: <BarChartOutlined />, label: '汇总看板' },
    { key: '/yida-compare', icon: <DiffOutlined />, label: '宜搭数据比对' },
    { key: '/import-export', icon: <CloudUploadOutlined />, label: '导入导出' },
    { key: '/audit', icon: <FileSearchOutlined />, label: '操作日志' },
    ...(user?.role === 'admin'
      ? [
          { key: '/users', icon: <TeamOutlined />, label: '账号管理' },
          { key: '/settings', icon: <SettingOutlined />, label: '系统设置' },
        ]
      : []),
  ]

  const selected = location.pathname.startsWith('/workbook/projects') ? '/workbook/projects'
    : location.pathname.startsWith('/workbook/fb') ? '/workbook/fb'
    : location.pathname

  return (
    <Layout style={{ height: '100vh' }}>
      <Sider collapsible collapsed={collapsed} onCollapse={setCollapsed} width={200} theme="dark">
        <div className="brand">
          <span className="brand-mark">M</span>
          {!collapsed && <span>市场部项目系统</span>}
        </div>
        <Menu
          theme="dark" mode="inline" selectedKeys={[selected]} items={items}
          onClick={(e) => navigate(e.key)}
        />
      </Sider>
      <Layout>
        <Header className="app-header">
          <div className="header-title">项目信息管理</div>
          <Space size={16}>
            {user?.role === 'admin' && <Tag color="blue">管理员</Tag>}
            <Dropdown
              menu={{
                items: [
                  { key: 'pwd', icon: <KeyOutlined />, label: '修改密码', onClick: () => navigate('/change-password') },
                  {
                    key: 'logout', icon: <LogoutOutlined />, label: '退出登录',
                    onClick: async () => { await logout(); navigate('/login', { replace: true }) },
                  },
                ],
              }}
            >
              <Space style={{ cursor: 'pointer' }}>
                <Avatar size={28} icon={<UserOutlined />} style={{ background: '#1668dc' }} />
                <span>{user?.display_name}</span>
              </Space>
            </Dropdown>
          </Space>
        </Header>
        <Content className="app-content">
          <Routes>
            <Route path="/workbook/projects" element={<WorkbookPage sheetKey="projects" />} />
            <Route path="/workbook/fb" element={<WorkbookPage sheetKey="fb" />} />
            <Route path="/dashboard" element={<DashboardPage />} />
            <Route path="/yida-compare" element={<YidaComparePage />} />
            <Route path="/import-export" element={<ImportExportPage />} />
            <Route path="/audit" element={<AuditLogsPage />} />
            <Route path="/users" element={<AdminOnly><UsersPage /></AdminOnly>} />
            <Route path="/settings" element={<AdminOnly><SettingsPage /></AdminOnly>} />
            <Route path="*" element={<Navigate to="/workbook/projects" replace />} />
          </Routes>
        </Content>
      </Layout>
      <AiAssistantWidget />
    </Layout>
  )
}
