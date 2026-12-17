import { useCallback, useEffect, useState } from 'react'
import { Alert, Button, Card, message, Skeleton, Table, Tag, Typography, Space } from 'antd'
import { api, EvalReport } from '../api'

const { Title, Text } = Typography

export default function EvalPage() {
  const [report, setReport] = useState<EvalReport | null>(null)
  const [loading, setLoading] = useState(false)

  const load = useCallback(() => {
    setLoading(true)
    api.evalReport()
      .then(setReport)
      .catch((e) => setReport({ error: String(e) }))
      .finally(() => setLoading(false))
  }, [])

  useEffect(() => { load() }, [load])

  const rerun = async () => {
    setLoading(true)
    try {
      setReport(await api.evalRun())
      message.success('评测已重跑')
    } catch (e) {
      message.error(String(e))
    } finally {
      setLoading(false)
    }
  }

  if (loading && !report) return <div className="page"><Skeleton active /></div>

  const cats = Object.entries(report?.by_category || {})

  return (
    <div className="page">
      <Title level={3} style={{ marginTop: 0 }}>评估</Title>
      <Card size="small" style={{ maxWidth: 960, marginBottom: 12 }}
        extra={<Button size="small" loading={loading} onClick={rerun}>重跑评测</Button>}>
        {report?.error ? <Alert type="error" message={report.error} /> : (
          <>
            <Space wrap style={{ marginBottom: 12 }}>
              <Tag>后端：{report?.backend || '-'}</Tag>
              <Tag color="green">题数 {report?.n ?? '-'}</Tag>
              <Tag color="blue">有本体 {report?.with_ontology_acc !== undefined ? (report.with_ontology_acc * 100).toFixed(0) + '%' : '-'}</Tag>
              <Tag>无本体基线 {report?.baseline_acc !== undefined ? (report.baseline_acc * 100).toFixed(0) + '%' : '-'}</Tag>
              <Tag color={report?.threshold_leaks_with_ontology ? 'red' : 'success'}>
                阈值泄露 {report?.threshold_leaks_with_ontology ?? '-'}
              </Tag>
            </Space>
            <Alert type="warning" showIcon
              message="题集与金标准由开发方编写、基线为简化对照，数字偏乐观；请在解读时结合原始报告与已知局限。" />
          </>
        )}
      </Card>

      {cats.length > 0 && (
        <Card size="small" title="按类别准确率" style={{ maxWidth: 960, marginBottom: 12 }}>
          <Table
            size="small" rowKey="k" pagination={false}
            dataSource={cats.map(([k, v]) => ({ k, ...v }))}
            columns={[
              { title: '类别', dataIndex: 'k' },
              { title: '题数', dataIndex: 'n', width: 80 },
              { title: '有本体', dataIndex: 'onto', width: 90 },
              { title: '有本体 Acc', dataIndex: 'onto_acc', width: 110, render: (v: number) => `${(v * 100).toFixed(0)}%` },
              { title: '无本体基线', dataIndex: 'base', width: 110 },
              { title: '基线 Acc', dataIndex: 'base_acc', width: 110, render: (v: number) => `${(v * 100).toFixed(0)}%` },
            ]}
          />
        </Card>
      )}

      {report?.retrieval_vs_citation && Object.keys(report.retrieval_vs_citation).length > 0 && (
        <Card size="small" title="检索 vs 引用（按域）" style={{ maxWidth: 960, marginBottom: 12 }}>
          <Table
            size="small" rowKey="k" pagination={false}
            dataSource={Object.entries(report.retrieval_vs_citation).map(([k, v]) => ({ k, ...v }))}
            columns={[
              { title: '域', dataIndex: 'k' },
              { title: '检索命中', dataIndex: 'retrieved', width: 110 },
              { title: '被引用', dataIndex: 'cited', width: 110 },
              { title: '引用率', dataIndex: 'citation_rate', width: 110, render: (v: number | null) => v ?? '-' },
            ]}
          />
        </Card>
      )}

      {report?.rows && report.rows.length > 0 && (
        <Card size="small" title="题目明细" style={{ maxWidth: 960 }}>
          <Table
            size="small" rowKey="id" dataSource={report.rows} pagination={{ pageSize: 10 }}
            columns={[
              { title: 'ID', dataIndex: 'id', width: 70 },
              { title: '类别', dataIndex: 'cat', width: 100 },
              { title: '问题', dataIndex: 'q' },
              {
                title: '有本体', dataIndex: 'onto_ok', width: 90,
                render: (v: boolean) => v ? <Tag color="success">通过</Tag> : <Tag color="error">未过</Tag>,
              },
              {
                title: '原因', dataIndex: 'onto_why', width: 260,
                render: (v: string[]) => (v || []).join('；'),
              },
            ]}
            expandable={{ expandedRowRender: (r) => (
              <div>
                <Text strong>有本体：</Text><pre className="mono">{r.onto_answer}</pre>
                <Text strong>无本体基线：</Text><pre className="mono">{r.base_answer}</pre>
              </div>
            ) }}
          />
        </Card>
      )}
    </div>
  )
}