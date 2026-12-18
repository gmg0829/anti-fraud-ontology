import { useCallback, useEffect, useState } from 'react'
import { Alert, Button, Card, Input, message, Popconfirm, Space, Table, Tag, Typography } from 'antd'
import { api, CiResult, Draft, Gap } from '../api'

const { Title, Text } = Typography

export default function GovernancePage() {
  const [ci, setCi] = useState<CiResult | null>(null)
  const [ciLoading, setCiLoading] = useState(false)
  const [gaps, setGaps] = useState<Gap[]>([])
  const [drafts, setDrafts] = useState<Draft[]>([])
  const [owners, setOwners] = useState<Record<string, string>>({})

  const refresh = useCallback(() => {
    api.gaps().then(setGaps).catch(() => setGaps([]))
    api.drafts().then(setDrafts).catch(() => setDrafts([]))
  }, [])

  useEffect(() => { refresh() }, [refresh])

  const runCi = async () => {
    setCiLoading(true)
    try {
      setCi(await api.ciValidate())
    } catch (e) {
      message.error(String(e))
    } finally {
      setCiLoading(false)
    }
  }

  const decide = async (d: Draft, action: 'approve' | 'reject' | 'revise') => {
    try {
      const r = await api.draftDecision(d.id, action, 'strategy_team')
      if (r.ok === false) message.error(r.message)
      else message.success(r.message)
      refresh()
    } catch (e) {
      message.error(String(e))
    }
  }

  const assign = async (g: Gap) => {
    const owner = (owners[g.id] || '').trim()
    if (!owner) { message.warning('请先填写负责人'); return }
    try {
      await api.assignGap(g.id, owner)
      message.success('已指派')
      refresh()
    } catch (e) {
      message.error(String(e))
    }
  }

  return (
    <div className="page">
      <Title level={3} style={{ marginTop: 0 }}>治理</Title>

      <Card size="small" title="CI 校验"
        extra={<Button type="primary" size="small" loading={ciLoading} onClick={runCi}>一键运行 ci/validate.py</Button>}
        style={{ marginBottom: 12 }}>
        {!ci && <Text type="secondary">点击运行校验，展示错误与警告（含规则冲突，如 R008/R011 及其声明的处理方式）。</Text>}
        {ci && (
          <>
            <Tag color={ci.ok ? 'success' : 'error'}>{ci.ok ? '通过' : `${ci.errors.length} 个错误`}</Tag>
            <Text type="secondary" style={{ marginLeft: 8 }}>
              {ci.counts.metrics} 指标 / {ci.counts.typologies} 手法 / {ci.counts.rules} 规则 / {ci.counts.actions} 动作 / {ci.counts.object_types} 对象类型
            </Text>
            {ci.errors.map((e, i) => <Alert key={i} style={{ marginTop: 6 }} type="error" message={e} />)}
            {ci.warnings.map((w, i) => <Alert key={`w${i}`} style={{ marginTop: 6 }} type="warning" message={w} />)}
          </>
        )}
      </Card>

      <Card size="small" title={`知识缺口队列（${gaps.length}）`} style={{ marginBottom: 12 }}>
        <Table<Gap>
          size="small" rowKey="id" pagination={{ pageSize: 6 }} dataSource={gaps}
          columns={[
            { title: '问题', dataIndex: 'question' },
            { title: '命中词', dataIndex: 'terms', width: 220, render: (v: string[]) => (v || []).join('，') },
            { title: '负责人', dataIndex: 'owner', width: 160, render: (v: string | undefined, r) => v || <Text type="secondary">未指派</Text> },
            {
              title: '操作', width: 260,
              render: (_, r) => (
                <Space>
                  <Input size="small" placeholder="负责人" value={owners[r.id] || ''}
                    onChange={(e) => setOwners((o) => ({ ...o, [r.id]: e.target.value }))} style={{ width: 110 }} />
                  <Button size="small" onClick={() => assign(r)}>指派</Button>
                </Space>
              ),
            },
          ]}
        />
      </Card>

      <Card size="small" title={`待审草稿（${drafts.length}）`}>
        <div style={{ marginBottom: 8, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <Text type="secondary">连接器来源的候选条目；通过 = 生成补丁 → 跑 CI → 本地 commit。</Text>
          <Button size="small" onClick={async () => {
            try {
              const r = await api.reviewReset()
              message.success(`已将 ${r.reset} 条恢复为待审（演示）`)
              refresh()
            } catch (e) {
              message.error(String(e as Error).replace(/^Error:\s*/, ''))
            }
          }}>全部恢复为待审</Button>
        </div>
        <Table<Draft>
          size="small" rowKey="id" dataSource={drafts} pagination={{ pageSize: 8 }}
          expandable={{ expandedRowRender: (d) => <pre className="mono" style={{ whiteSpace: 'pre-wrap' }}>{d.body}</pre> }}
          columns={[
            { title: '标题', dataIndex: 'title' },
            { title: '来源', dataIndex: 'source', width: 110, render: (v: string) => <Tag>{v === 'rule_config' ? '规则配置' : v === 'case_closure' ? '案件结案' : v}</Tag> },
            { title: '状态', dataIndex: 'status', width: 100, render: (v: string) => <Tag color={v === 'pending' ? 'processing' : v === 'approved' ? 'success' : 'default'}>{v}</Tag> },
            { title: '权威度', dataIndex: 'authority', width: 90, render: (v: number) => <b>{v}</b> },
            { title: '更新时间', dataIndex: 'updated', width: 180 },
            {
              title: '操作', width: 320,
              render: (_, d) => (
                <Space>
                  <Popconfirm title="通过（生成 YAML 补丁 + 跑 CI + 本地 commit）" onConfirm={() => decide(d, 'approve')}>
                    <Button size="small" type="primary" disabled={d.status !== 'pending'}>通过</Button>
                  </Popconfirm>
                  <Button size="small" disabled={d.status !== 'pending'} onClick={() => decide(d, 'revise')}>修改后通过</Button>
                  <Popconfirm title="驳回该草稿？" onConfirm={() => decide(d, 'reject')}>
                    <Button size="small" danger disabled={d.status !== 'pending'}>驳回</Button>
                  </Popconfirm>
                </Space>
              ),
            },
          ]}
        />
        <Text type="secondary" style={{ display: 'block', marginTop: 8 }}>
          通过 = 生成变更草稿 → 运行 ci/validate.py → 人工审核 → 本地 git commit（带审核人）。本界面不直接改写 YAML 绕过 CI，也不推送远端。
        </Text>
      </Card>
    </div>
  )
}