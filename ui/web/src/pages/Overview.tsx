import { useEffect, useState } from 'react'
import { Card, Col, Row, Skeleton, Statistic, Table, Tag, Typography } from 'antd'
import { AppstoreOutlined, AuditOutlined, BulbOutlined, FireOutlined } from '@ant-design/icons'
import { api, Overview as OverviewT } from '../api'

const { Title, Text } = Typography
const KIND_ORDER = ['指标', '手法', '规则', '动作', '对象类型']

export default function Overview() {
  const [data, setData] = useState<OverviewT | null>(null)
  const [err, setErr] = useState('')

  useEffect(() => {
    api.overview().then(setData).catch((e) => setErr(String(e)))
  }, [])

  if (err) return <div className="page"><Text type="danger">加载失败：{err}</Text></div>
  if (!data) return <div className="page"><Skeleton active /></div>

  return (
    <div className="page">
      <Title level={3} style={{ marginTop: 0 }}>总览</Title>

      <Row gutter={[12, 12]}>
        {data.domains.map((d) => (
          <Col xs={24} md={8} key={d.id}>
            <Card title={d.name} extra={<Tag>{d.version}</Tag>} size="small">
              <Text type="secondary">{d.subtitle}</Text>
              <div style={{ marginTop: 8, display: 'flex', flexWrap: 'wrap', gap: 10 }}>
                {KIND_ORDER.map((k) => (
                  <span key={k}>
                    <AppstoreOutlined /> {k} <b>{d.counts[k] ?? 0}</b>
                  </span>
                ))}
              </div>
              <div style={{ marginTop: 10 }} className="muted small">
                认证率 {Math.round(d.cert_rate * 100)}% · 负责人 {d.owner || '-'}
              </div>
            </Card>
          </Col>
        ))}
        <Col xs={24} md={8}>
          <Card title="健康指标" size="small">
            <Row gutter={8}>
              <Col span={8}><Statistic title="检索命中" value={data.health.retrieved} /></Col>
              <Col span={8}><Statistic title="被引用" value={data.health.cited} /></Col>
              <Col span={8}><Statistic title="引用率" value={data.health.citation_rate} /></Col>
            </Row>
            <div style={{ marginTop: 10 }}>
              <BulbOutlined /> 知识缺口 <b>{data.health.gap_count}</b> 条
              <AuditOutlined style={{ marginLeft: 16 }} /> 待审草稿见「治理」
            </div>
          </Card>
        </Col>
      </Row>

      <Card title="最近变更" size="small" style={{ marginTop: 12 }}>
        <Table<{ id: string; name?: string; kind: string; type_label: string; domain_name?: string; version?: string; owner?: string; recorded_at?: string }>
          size="small" rowKey="id" pagination={false}
          dataSource={data.recent_changes}
          columns={[
            { title: 'ID', dataIndex: 'id', width: 90 },
            { title: '名称', dataIndex: 'name' },
            { title: '类型', dataIndex: 'type_label', width: 90, render: (v: string) => <Tag>{v}</Tag> },
            { title: '域', dataIndex: 'domain_name', width: 130 },
            { title: '版本', dataIndex: 'version', width: 80 },
            { title: '负责人', dataIndex: 'owner', width: 150 },
            { title: '录入时间', dataIndex: 'recorded_at', width: 190 },
          ]}
        />
      </Card>

      <Card size="small" style={{ marginTop: 12 }}>
        <Text type="secondary">
          <FireOutlined /> 说明：本题库与金标准由开发方编写、基线为简化对照，数字偏乐观；有价值的是可复现的对比框架与零泄露。
        </Text>
      </Card>
    </div>
  )
}