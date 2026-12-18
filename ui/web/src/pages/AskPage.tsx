import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Alert, Button, Card, Input, List, Space, Switch, Tag, Typography, message } from 'antd'
import { RobotOutlined } from '@ant-design/icons'
import { api, AskResult } from '../api'

const { Title, Text, Paragraph } = Typography
const PRESETS = [
  '电诈域新开户的账户有多少个？',
  '营销口径下新开户账户有多少？',
  '规则R005为什么会触发？',
  'R001的阈值是多少？',
  '过账快是什么意思？',
]

export default function AskPage() {
  const navigate = useNavigate()
  const [q, setQ] = useState('')
  const [result, setResult] = useState<AskResult | null>(null)
  const [loading, setLoading] = useState(false)
  const [baseline, setBaseline] = useState(false)
  const [err, setErr] = useState('')

  const ask = async (question: string) => {
    setQ(question)
    setLoading(true)
    setErr('')
    try {
      const r = await api.ask({ q: question, compare_baseline: baseline })
      setResult(r)
    } catch (e) {
      setErr(String(e))
      setResult(null)
    } finally {
      setLoading(false)
    }
  }

  const jumpToCitation = async (pageId: string) => {
    try {
      const m = await api.conceptByPage(pageId)
      if (m.concept_id) navigate(`/concepts/${m.concept_id}`)
      else message.info('该引用暂无对应概念，无法跳转')
    } catch (e) {
      message.info('无法解析该引用：' + (e instanceof Error ? e.message : String(e)))
    }
  }

  return (
    <div className="page">
      <Title level={3} style={{ marginTop: 0 }}>策略分析助手</Title>
      <Card size="small" style={{ maxWidth: 900 }}>
        <Space.Compact style={{ width: '100%' }}>
          <Input.Search
            enterButton="提问"
            size="large" placeholder="例如：电诈域新开户的账户有多少个？"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onSearch={(v) => v && ask(v)}
            loading={loading}
          />
        </Space.Compact>
        <div style={{ marginTop: 10, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <Space wrap>
            {PRESETS.map((p) => <Button key={p} size="small" onClick={() => ask(p)}>{p}</Button>)}
          </Space>
          <Space>
            <Text type="secondary">对照无本体基线</Text>
            <Switch checked={baseline} onChange={setBaseline} />
          </Space>
        </div>
      </Card>

      {err && <Alert style={{ marginTop: 12 }} type="error" message={err} />}

      {result && (
        <Card style={{ marginTop: 12, maxWidth: 900 }} title={<Space><RobotOutlined />答案</Space>}>
          <Paragraph style={{ fontSize: 14 }}>{result.text}</Paragraph>

          {result.gaps && result.gaps.length > 0 && (
            <Alert style={{ marginBottom: 10 }} type="info" showIcon message="已进入知识缺口队列，请策略团队补充定义。"
              description={result.gaps.join(' / ')} />
          )}

          {result.citations && result.citations.length > 0 && (
            <div style={{ marginBottom: 10 }}>
              <Text strong>引用：</Text>
              <Space wrap size={4} style={{ marginTop: 4 }}>
                {result.citations.map((c, i) => (
                  <Tag key={i} color="blue" style={{ cursor: 'pointer' }} onClick={() => jumpToCitation(c.id)}>
                    {c.kind}:{c.title} {c.domain ? `(${c.domain.replace('domains/', '')})` : ''}
                  </Tag>
                ))}
              </Space>
            </div>
          )}

          {result.sql && result.sql.length > 0 && (
            <Card size="small" title="执行 SQL（只读）" style={{ marginTop: 8 }}>
              {result.sql.map((s, i) => <pre key={i} className="mono" style={{ background: '#f6f8fa', padding: 8, borderRadius: 6 }}>{s}</pre>)}
            </Card>
          )}

          {result.baseline && (
            <Card size="small" title="无本体基线（对照）" style={{ marginTop: 8 }}>
              <Text type="secondary">{result.baseline.text}</Text>
            </Card>
          )}
        </Card>
      )}

      <Card size="small" style={{ marginTop: 12, maxWidth: 900 }}>
        <Text type="secondary">
          提示：数值均由 SQL 在合成 DuckDB 数仓上计算，LLM（若配置）只负责措辞。受限阈值仅 strategy_team 可见；
          无法回答的问题自动进入缺口队列（见「治理」）。
        </Text>
      </Card>
    </div>
  )
}