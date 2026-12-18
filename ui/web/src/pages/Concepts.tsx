import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Input, Select, Space, Table, Tabs, Tag, Typography, DatePicker } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import dayjs from 'dayjs'
import { api, ConceptRow } from '../api'

const { Title } = Typography
const TYPES = ['Metric', 'Typology', 'Rule', 'ActionType', 'ObjectType', 'Policy']
const TYPE_LABEL: Record<string, string> = {
  Metric: '指标', Typology: '手法', Rule: '规则', ActionType: '动作', ObjectType: '对象类型', Policy: '政策',
}

export default function Concepts() {
  const [rows, setRows] = useState<ConceptRow[]>([])
  const [loading, setLoading] = useState(false)
  const [type, setType] = useState<string>('Metric')
  const [domain, setDomain] = useState<string>('')
  const [q, setQ] = useState('')
  const [asof, setAsof] = useState<string | undefined>(undefined)

  useEffect(() => {
    setLoading(true)
    api.concepts({ type, domain: domain || undefined, q: q || undefined, asof })
      .then(setRows)
      .catch(() => setRows([]))
      .finally(() => setLoading(false))
  }, [type, domain, q, asof])

  const columns: ColumnsType<ConceptRow> = useMemo(() => [
    { title: 'ID', dataIndex: 'id', width: 100, render: (v) => <Link to={`/concepts/${v}${asof ? `?asof=${asof}` : ''}`}><b>{v}</b></Link> },
    { title: '名称', dataIndex: 'name' },
    { title: '域', dataIndex: 'domain_name', width: 120, render: (v: string, r: ConceptRow) => <Tag>{v || r.domain}</Tag> },
    { title: '版本', dataIndex: 'version', width: 90 },
    { title: '认证', dataIndex: 'certified', width: 70, render: (v: boolean) => v ? <Tag color="success">已认证</Tag> : <Tag>未认证</Tag> },
    { title: '负责人', dataIndex: 'owner', width: 170 },
    {
      title: '生效期', key: 'valid', width: 200,
      render: (_, r) => `${r.valid_from || '-'} → ${r.valid_to || '∞'}`,
    },
  ], [])

  return (
    <div className="page">
      <Title level={3} style={{ marginTop: 0 }}>概念浏览</Title>
      <Space wrap style={{ marginBottom: 12 }}>
        <Tabs
          style={{ marginBottom: 0 }}
          activeKey={type}
          onChange={setType}
          items={TYPES.map((t) => ({ key: t, label: TYPE_LABEL[t] }))}
        />
        <Select
          allowClear placeholder="全部域" style={{ width: 150 }}
          value={domain || undefined}
          onChange={(v) => setDomain(v || '')}
          options={[
            { value: 'common', label: '公共域' },
            { value: 'telecom-fraud', label: '电信网络诈骗域' },
            { value: 'marketing', label: '营销域' },
          ]}
        />
        <Input.Search allowClear placeholder="搜索名称/同义词/ID" style={{ width: 260 }} value={q}
          onChange={(e) => setQ(e.target.value)} onSearch={(v) => setQ(v)} />
        <DatePicker
          placeholder="查看日期（双时态）" allowClear
          value={asof ? dayjs(asof) : null}
          onChange={(d) => setAsof(d ? d.format('YYYY-MM-DD') : undefined)}
        />
      </Space>
      <Table<ConceptRow> rowKey="id" loading={loading} dataSource={rows} columns={columns} size="small" />
    </div>
  )
}