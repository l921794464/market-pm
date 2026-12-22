import { Card } from 'antd'
import { ReactNode } from 'react'

export default function ChartCard({ title, children, extra }: { title: string; children: ReactNode; extra?: ReactNode }) {
  return (
    <Card
      size="small"
      title={<span style={{ fontSize: 13, fontWeight: 600 }}>{title}</span>}
      extra={extra}
      styles={{ body: { padding: 6 } }}
      style={{ height: '100%' }}
    >
      {children}
    </Card>
  )
}
