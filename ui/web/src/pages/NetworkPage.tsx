import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Alert, Card, Col, Empty, Input, Row, Skeleton, Space, Statistic, Table, Tabs, Tag, Typography, message } from 'antd'
import { NodeIndexOutlined } from '@ant-design/icons'
import cytoscape from 'cytoscape'
import type { Core, ElementDefinition } from 'cytoscape'
import {
  api, AccountNetwork, NetworkResolved, NetworkSummary, RingDetail, RingRow, SharedMedia,
} from '../api'

const { Title, Text } = Typography

const NODE_COLOR: Record<string, string> = { account: '#1d5b9e', device: '#c0392b', ip: '#7c4d9e' }

function RingGraph({ detail }: { detail: RingDetail }) {
  const ref = useRef<HTMLDivElement>(null)
  const cyRef = useRef<Core | null>(null)

  const elements: ElementDefinition[] = useMemo(() => {
    const nodes: ElementDefinition[] = detail.graph.nodes.map((n) => ({
      data: { id: n.id, label: n.label, kind: n.kind, color: NODE_COLOR[n.kind] || '#999' },
    }))
    const edges: ElementDefinition[] = detail.graph.edges.map((e, i) => ({
      data: { id: `e${i}`, source: e.source, target: e.target, label: e.label },
    }))
    return [...nodes, ...edges]
  }, [detail])

  useEffect(() => {
    if (!ref.current || elements.length === 0) return
    cyRef.current?.destroy()
    cyRef.current = null
    const cy = cytoscape({
      container: ref.current,
      elements,
      layout: { name: 'cose', animate: false, padding: 20, nodeRepulsion: 9000, idealEdgeLength: 80 },
      style: [
        {
          selector: 'node',
          style: {
            'background-color': 'data(color)', label: 'data(label)', 'font-size': 10, color: '#333',
            width: 52, height: 52, 'border-width': 1, 'border-color': '#bbb',
          },
        },
        {
          selector: 'edge',
          style: {
            width: 1.4, 'line-color': '#b7c3d0', 'curve-style': 'bezier', 'target-arrow-shape': 'triangle',
            'target-arrow-color': '#b7c3d0', label: 'data(label)', 'font-size': 8, color: '#777',
            'text-rotation': 'autorotate',
          },
        },
      ],
    })
    cyRef.current = cy
    return () => { cy.destroy(); cyRef.current = null }
  }, [elements])

  if (elements.length === 0) return <Empty description="该团伙暂无共用媒介数据" />
  return <div ref={ref} style={{ height: 340, width: '100%' }} />
}

export default function NetworkPage() {
  const [summary, setSummary] = useState<NetworkSummary | null>(null)
  const [rings, setRings] = useState<RingRow[]>([])
  const [resolved, setResolved] = useState<NetworkResolved | null>(null)
  const [ring, setRing] = useState<RingDetail | null>(null)
  const [account, setAccount] = useState<AccountNetwork | null>(null)
  const [loading, setLoading] = useState(true)
  const [ringLoading, setRingLoading] = useState(false)

  const loadRing = useCallback((id: string) => {
    setRingLoading(true)
    api.networkRing(id).then(setRing).catch((e) => message.error(String(e))).finally(() => setRingLoading(false))
  }, [])

  useEffect(() => {
    setLoading(true)
    Promise.all([api.networkSummary(), api.networkRings(), api.networkResolved(50)])
      .then(([s, r, rp]) => {
        setSummary(s); setRings(r); setResolved(rp)
        if (r.length > 0) loadRing(r[0].ring_id)
      })
      .catch((e) => message.error(String(e)))
      .finally(() => setLoading(false))
  }, [loadRing])

  const lookup = (aid: string) => {
    const v = aid.trim()
    if (!v) return
    api.networkAccount(v).then(setAccount).catch((e) => message.error(String(e).replace(/^Error:\s*/, '')))
  }

  if (loading) return <div className="page"><Skeleton active /></div>

  return (
    <div className="page">
      <Title level={3} style={{ marginTop: 0 }}><NodeIndexOutlined /> 团伙图谱</Title>

      <Row gutter={[12, 12]}>
        <Col xs={12} md={4}><Card size="small"><Statistic title="解析实体" value={summary?.resolved_persons ?? 0} /></Card></Col>
        <Col xs={12} md={4}><Card size="small"><Statistic title="自动归并" value={summary?.auto_merged_persons ?? 0} /></Card></Col>
        <Col xs={12} md={4}><Card size="small"><Statistic title="人工复核候选" value={summary?.review_candidates ?? 0} /></Card></Col>
        <Col xs={12} md={4}><Card size="small"><Statistic title="团伙" value={summary?.rings ?? 0} /></Card></Col>
        <Col xs={12} md={4}><Card size="small"><Statistic title="团伙账户" value={summary?.ring_accounts ?? 0} /></Card></Col>
        <Col xs={12} md={4}><Card size="small"><Statistic title="高频媒介(降权)" value={summary?.high_frequency_media_count ?? 0} /></Card></Col>
      </Row>

      <Card size="small" style={{ marginTop: 12, maxWidth: 900 }}
        extra={<Input.Search allowClear placeholder="输入账户号查询，如 A001881" style={{ width: 260 }}
          onSearch={lookup} enterButton="查询" />}>
        {!account && <Text type="secondary">账户查询：返回所属团伙、解析实体与共用媒介（含被降权的高频媒介）。</Text>}
        {account && (
          <Space direction="vertical" size={4} style={{ width: '100%' }}>
            <Text><b>{account.account_id}</b>（客户号 {account.customer_id}）</Text>
            {account.ring
              ? <Tag color="red">团伙 {account.ring.ring_id} · 风险分 {account.ring.risk_score} · {account.ring.status}</Tag>
              : <Tag>未落入任何团伙</Tag>}
            {account.resolved && (
              <Text type="secondary">解析实体 {account.resolved.resolved_id}（置信度 {account.resolved.confidence}，
                合并 {account.resolved.customer_count} 个客户号，证据：{account.resolved.evidence}）</Text>
            )}
            <Table<SharedMedia>
              size="small" rowKey={(r) => `${r.media_type}:${r.media_value}`} pagination={false}
              dataSource={account.shared_media}
              columns={[
                { title: '媒介', dataIndex: 'media_type', width: 80, render: (v: string) => v === 'device' ? '设备' : 'IP' },
                { title: '值', dataIndex: 'media_value' },
                { title: '关联账户数', dataIndex: 'account_count', width: 110 },
                {
                  title: '降权', dataIndex: 'high_frequency', width: 150,
                  render: (v: boolean, r) => v ? <Tag color="orange">高频 ×{r.weight_factor}（{r.flag_reason}）</Tag> : <Tag>正常</Tag>,
                },
              ]}
            />
          </Space>
        )}
      </Card>

      <Tabs
        style={{ marginTop: 12 }}
        items={[
          {
            key: 'rings', label: `团伙（${rings.length}）`,
            children: (
              <Row gutter={[12, 12]}>
                <Col xs={24} lg={10}>
                  <Card size="small" title="候选团伙">
                    <Table<RingRow>
                      size="small" rowKey="ring_id" pagination={false} dataSource={rings}
                      onRow={(r) => ({ onClick: () => loadRing(r.ring_id), style: { cursor: 'pointer' } })}
                      columns={[
                        { title: 'ID', dataIndex: 'ring_id', width: 96 },
                        { title: '账户', dataIndex: 'account_count', width: 64 },
                        { title: '涉案', dataIndex: 'case_accounts', width: 64 },
                        { title: '风险分', dataIndex: 'risk_score', width: 76, render: (v: number) => <b>{v}</b> },
                        { title: '状态', dataIndex: 'status', width: 80, render: (v: string) => <Tag color={v === '已确认' ? 'red' : 'default'}>{v}</Tag> },
                      ]}
                    />
                  </Card>
                </Col>
                <Col xs={24} lg={14}>
                  <Card size="small" title={ring ? `${ring.ring_id} 详情` : '团伙详情'} loading={ringLoading}>
                    {!ring && <Empty description="选择左侧团伙查看成员与共用媒介图谱" />}
                    {ring && (
                      <Space direction="vertical" size={8} style={{ width: '100%' }}>
                        <Alert type="warning" showIcon message={ring.summary} />
                        <Space wrap>
                          <Tag color="red">风险分 {ring.risk_score}</Tag>
                          <Tag>{ring.status}</Tag>
                          <Tag>共用设备 {ring.device_count}</Tag>
                          <Tag>共用IP {ring.ip_count}</Tag>
                          {ring.detected_at && <Tag>检测日 {ring.detected_at}</Tag>}
                        </Space>
                        <RingGraph detail={ring} />
                        <Table
                          size="small" rowKey={(r) => `${r.media_type}:${r.media_value}`} pagination={false}
                          dataSource={ring.media}
                          columns={[
                            { title: '媒介', dataIndex: 'media_type', width: 70, render: (v: string) => v === 'device' ? '设备' : 'IP' },
                            { title: '值', dataIndex: 'media_value' },
                            { title: '成员共用', dataIndex: 'member_accounts', width: 90 },
                            { title: '全量账户数', dataIndex: 'account_count', width: 100 },
                            {
                              title: '权重', dataIndex: 'weight_factor', width: 110,
                              render: (v: number, r) => r.high_frequency ? <Tag color="orange">×{v}（降权）</Tag> : <Tag>×{v}</Tag>,
                            },
                          ]}
                        />
                        <Table
                          size="small" rowKey="account_id" pagination={{ pageSize: 8 }} dataSource={ring.members}
                          columns={[
                            { title: '账户', dataIndex: 'account_id', width: 110 },
                            { title: '客户号', dataIndex: 'customer_id', width: 110 },
                            { title: '共用设备', dataIndex: 'shared_devices', width: 90 },
                            { title: '共用IP', dataIndex: 'shared_ips', width: 80 },
                            { title: '案件数', dataIndex: 'case_count', width: 80 },
                          ]}
                        />
                      </Space>
                    )}
                  </Card>
                </Col>
              </Row>
            ),
          },
          {
            key: 'resolved', label: `解析实体（合并 ${resolved?.resolved.length ?? 0}）`,
            children: (
              <Row gutter={[12, 12]}>
                <Col xs={24} lg={12}>
                  <Card size="small" title="自动归并的解析实体（置信度 ≥ 0.8）">
                    <Table
                      size="small" rowKey="resolved_id" pagination={{ pageSize: 8 }}
                      dataSource={resolved?.resolved ?? []}
                      expandable={{ expandedRowRender: (r) => (
                        <div>
                          {r.members.map((m) => (
                            <div key={m.customer_id}><Tag>{m.customer_id}</Tag> 置信度 {m.confidence} · {m.evidence}</div>
                          ))}
                        </div>
                      ) }}
                      columns={[
                        { title: '解析实体', dataIndex: 'resolved_id', width: 100 },
                        { title: '客户号数', dataIndex: 'customer_count', width: 90 },
                        { title: '账户数', dataIndex: 'account_count', width: 80 },
                        { title: '置信度', dataIndex: 'confidence', width: 90, render: (v: number) => <b>{v}</b> },
                        { title: '证据', dataIndex: 'evidence' },
                      ]}
                    />
                  </Card>
                </Col>
                <Col xs={24} lg={12}>
                  <Card size="small" title={`人工复核候选（0.5 ≤ 置信度 < 0.8）`}>
                    <Table
                      size="small" rowKey="candidate_id" pagination={{ pageSize: 8 }}
                      dataSource={resolved?.review_candidates ?? []}
                      columns={[
                        { title: '候选', dataIndex: 'candidate_id', width: 90 },
                        { title: '客户A', dataIndex: 'customer_a', width: 90 },
                        { title: '客户B', dataIndex: 'customer_b', width: 90 },
                        { title: '置信度', dataIndex: 'confidence', width: 80, render: (v: number) => <b>{v}</b> },
                        { title: '证据', dataIndex: 'evidence' },
                        { title: '决策', dataIndex: 'decision', width: 110, render: (v: string) => <Tag color="gold">{v}</Tag> },
                      ]}
                    />
                  </Card>
                </Col>
              </Row>
            ),
          },
          {
            key: 'hubs', label: `高频共享媒介（${summary?.high_frequency_media.length ?? 0}）`,
            children: (
              <Card size="small" title="已被降权、不单独形成团伙连通边的高频媒介">
                <Alert style={{ marginBottom: 8 }} type="info" showIcon
                  message="判定：关联账户数 > 所在城市 P99 且 ≥ 10 个账户；边权重 ×0.1（低于 0.3 的边不参与团伙连通）。" />
                <Table<SharedMedia>
                  size="small" rowKey={(r) => `${r.media_type}:${r.media_value}`} pagination={false}
                  dataSource={summary?.high_frequency_media ?? []}
                  columns={[
                    { title: '媒介', dataIndex: 'media_type', width: 80, render: (v: string) => v === 'device' ? '设备' : 'IP' },
                    { title: '值', dataIndex: 'media_value' },
                    { title: '城市', dataIndex: 'city', width: 100 },
                    { title: '关联账户数', dataIndex: 'account_count', width: 110 },
                    { title: '城市P99', dataIndex: 'city_p99', width: 90 },
                    { title: '权重', dataIndex: 'weight_factor', width: 90, render: (v: number) => <Tag color="orange">×{v}</Tag> },
                    { title: '原因', dataIndex: 'flag_reason' },
                  ]}
                />
              </Card>
            ),
          },
        ]}
      />

      <Card size="small" style={{ marginTop: 12 }}>
        <Text type="secondary">
          物化逻辑见 <code>warehouse/build_network.py</code>；对象定义（证据权重、归并策略、降权规则）见{' '}
          <Link to="/concepts/ResolvedPerson">ResolvedPerson</Link> / <Link to="/concepts/Ring">Ring</Link>。
          团伙成员与共用媒介均为合成数据，仅供展示，不触发任何处置动作。
        </Text>
      </Card>
    </div>
  )
}
