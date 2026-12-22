import { useRef, useState } from 'react'
import { Button, Tooltip, message } from 'antd'
import { FolderOpenOutlined } from '@ant-design/icons'
import { api } from '../api/client'

type FolderInfo = {
  path: string
  exists: boolean
  allowed: boolean
  is_local: boolean
  protocol_url: string
  shortcut_url: string
}

/**
 * 资料按钮：
 * - 服务器本机访问：由后端直接打开资源管理器
 * - 远程电脑访问：用 projectfolder:// 协议唤起客户端本机的资源管理器（需安装一次打开助手）
 */
export default function FolderOpenButton({ sheetKey, id }: { sheetKey: string; id: number }) {
  const [loading, setLoading] = useState(false)
  const cache = useRef<FolderInfo | null>(null)

  // 悬停时预取路径，保证点击时能同步触发协议跳转（避免被浏览器当作非用户手势拦截）
  const prefetch = () => {
    if (cache.current) return
    api.folderPath(sheetKey, id).then((d: FolderInfo) => { cache.current = d }).catch(() => {})
  }

  const open = async () => {
    setLoading(true)
    try {
      const info: FolderInfo = cache.current || await api.folderPath(sheetKey, id)
      cache.current = info

      if (!info.allowed) {
        message.error('路径不在允许目录范围内')
        return
      }

      if (info.is_local) {
        // 服务器本机：exists 检查在服务器上有意义
        if (!info.exists) {
          message.error(`文件夹不存在：${info.path}`)
          return
        }
        await api.openFolder(sheetKey, id)
        message.success('已打开项目资料文件夹')
        return
      }

      // 远程电脑：跳过服务器 exists 检查（UNC 路径可达性只能由客户端 VBS 本机验证）
      window.location.href = info.protocol_url
      message.open({
        type: 'info',
        duration: 8,
        content: (
          <span>
            若没有自动打开，请先在当前电脑
            <a href={api.assistantUrl()} style={{ margin: '0 2px' }}>下载并安装打开助手</a>
            （仅一次），或
            <a href={api.shortcutUrl(sheetKey, id)} style={{ margin: '0 2px' }}>下载 .url 快捷方式</a>
          </span>
        ),
      })
    } catch (e: any) {
      message.error(e.message || '打开失败')
    } finally {
      setLoading(false)
    }
  }

  return (
    <Tooltip title="打开项目资料文件夹">
      <Button size="small" icon={<FolderOpenOutlined />} loading={loading} onMouseEnter={prefetch} onClick={open}>
        资料
      </Button>
    </Tooltip>
  )
}
