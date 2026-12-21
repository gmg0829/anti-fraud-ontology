import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import {
  Alert, Button, Card, Descriptions, Divider, message, Skeleton, Space, Table, Tag, Timeline, Typography,
} from 'antd'
import { CodeOutlined, ExperimentOutlined, PlayCircleOutlined } from '@ant-design/icons'
import { api, ConceptDetail, MatchCandidate, Materialized, MetricRun, ObjectProperty, ObjectRelation, ResolvedPersonRow, RingRow } from '../api'

const { Title, Text, Paragraph } = Typography

export default function ConceptDetailPage() {
  const { cid } = useParams()
  const [c, setC] = useState<ConceptDetail | null>(null)
  const [err, setErr] = useState('')
  const [run, setRun] = useState<MetricRun | null>(null)
  const [running, setRunning] = useState(false)

  useEffect(() => {
    if (!cid) return
    setC(null); setRun(null); setErr('')
    let stale = false
    const asof = new URLSearchParams(window.location.search).get('asof') || undefined
    api.concept(cid, asof).then((d) => { if (!stale) setC(d) }).catch((e) => { if (!stale) setErr(String(e)) })
    return () => { stale = true }
  }, [cid])

  if (err) return <div className="page"><Alert type="error" message={err} /></div>
  if (!c) return <div className="page"><Skeleton active /></div>

  const runMetric = () => {
    setRunning(true)
    api.runMetric(c.id).then((r) => {
      setRun(r)
      message.success(`试算完成：共 ${r.total_rows} 行`)
    }).catch((e) => message.error(String(e))).finally(() => setRunning(false))
  }

  return (
    <div className="page">
      <Space style={{ marginBottom: 8 }}>
        <Link to="/concepts">← 返回</Link>
      </Space>
      <Title level={3} style={{ marginTop: 0 }}>
        {c.id} {c.name}
        <Tag style={{ marginLeft: 10 }}>{c.type_label}</Tag>
        <Tag color="blue">{c.domain_name}</Tag>
        {c.certified && <Tag color="success">已认证</Tag>}
      </Title>

      <Descriptions column={3} size="small" bordered style={{ marginBottom: 12 }}>
        <Descriptions.Item label="版本">{c.version}</Descriptions.Item>
        <Descriptions.Item label="负责人">{c.owner}</Descriptions.Item>
        <Descriptions.Item label="生效期">{c.valid_from || '-'} → {c.valid_to || '∞'}</Descriptions.Item>
        {c.synonyms && c.synonyms.length > 0 && (
          <Descriptions.Item label="同义词" span={3}>{c.synonyms.map((s, i) => <Tag key={i}>{s}</Tag>)}</Descriptions.Item>
        )}
      </Descriptions>

      {c.kind === 'Metric' && <MetricView c={c} run={run} running={running} onRun={runMetric} />}
      {c.kind === 'Typology' && <TypologyView c={c} />}
      {c.kind === 'Rule' && <RuleView c={c} />}
      {c.kind === 'ActionType' && <ActionView c={c} />}
      {c.kind === 'ObjectType' && <ObjectView c={c} />}
      {c.kind === 'Policy' && <PolicyView c={c} />}
    </div>
  )
}

// ---------------------------------------------------------------- Metric
function MetricView({ c, run, running, onRun }: { c: ConceptDetail; run: MetricRun | null; running: boolean; onRun: () => void }) {
  return (
    <>
      <Card size="small" title="口径定义" style={{ marginBottom: 12 }}>
        <Paragraph>{c.definition}</Paragraph>
        <Space wrap>
          <Tag>粒度：{c.grain}</Tag>
          <Tag>窗口：{c.window}</Tag>
          <Tag>时效：{c.latency}</Tag>
          <Tag>认证：{c.certified ? '已认证' : '未认证'}</Tag>
        </Space>
        {c.redefines && (
          <Alert style={{ marginTop: 10 }} type="info" showIcon
            message={`域内重定义：与 ${c.redefines.other} 同名（${c.redefines.concept}），原因：${c.redefines.reason}`} />
        )}
      </Card>

      <Card
        size="small" title="SQL（只读，可在 DuckDB 上试算）" style={{ marginBottom: 12 }}
        extra={<Space>
          <Tag>返回 (key, value)</Tag>
          <Button size="small" type="primary" icon={<PlayCircleOutlined />} loading={running} onClick={onRun}>试算</Button>
        </Space>}
      >
        <pre className="mono" style={{ background: '#f6f8fa', padding: 10, borderRadius: 6, overflow: 'auto' }}>{c.sql}</pre>
        {run && (
          <>
            <Divider style={{ margin: '10px 0' }} />
            <Text strong><ExperimentOutlined /> 试算结果（前 {Math.min(run.rows.length, 20)} / {run.total_rows} 行）</Text>
            <Space wrap style={{ margin: '6px 0' }}>
              <Tag>行数 {run.summary.n}</Tag>
              {run.summary.value_min !== undefined && <Tag>min {run.summary.value_min}</Tag>}
              {run.summary.value_max !== undefined && <Tag>max {run.summary.value_max}</Tag>}
              {run.summary.value_avg !== undefined && <Tag>avg {run.summary.value_avg}</Tag>}
              {run.summary.value_nonzero !== undefined && <Tag>非零 {run.summary.value_nonzero}</Tag>}
            </Space>
            <Table<Record<string, unknown>>
              size="small" pagination={{ pageSize: 10 }} bordered
              dataSource={run.rows.map((r, i) => ({ key: i, ...r }))}
              columns={run.columns.map((col) => ({ title: col, dataIndex: col, render: (v: unknown) => String(v ?? '') }))}
            />
          </>
        )}
      </Card>

      <Space size="large" wrap>
        {c.referenced_by_rules && c.referenced_by_rules.length > 0 && (
          <div>
            <Text strong>被规则引用：</Text>
            {c.referenced_by_rules.map((rid) => <Link key={rid} to={`/concepts/${rid}`}><Tag color="geekblue">{rid}</Tag></Link>)}
          </div>
        )}
        {c.referenced_by_typologies && c.referenced_by_typologies.length > 0 && (
          <div>
            <Text strong>被手法引用：</Text>
            {c.referenced_by_typologies.map((tid) => <Link key={tid} to={`/concepts/${tid}`}><Tag color="purple">{tid}</Tag></Link>)}
          </div>
        )}
        {c.tables && c.tables.length > 0 && (
          <div>
            <Text strong>承载表：</Text>
            {c.tables.map((t) => <Tag key={t}>{t}</Tag>)}
          </div>
        )}
      </Space>
      {c.change_log && c.change_log.length > 0 && <ChangeLog entries={c.change_log} />}
    </>
  )
}

// ---------------------------------------------------------------- Typology
function TypologyView({ c }: { c: ConceptDetail }) {
  return (
    <>
      <Card size="small" title="手法描述" style={{ marginBottom: 12 }}>
        <Paragraph>{c.description}</Paragraph>
        <Table<TypFeature>
          size="small" pagination={false} rowKey="feature" dataSource={(c.features || []).map((f, i) => ({ ...f, rowKey: i }))}
          columns={[
            { title: '特征', dataIndex: 'feature' },
            { title: '指标', dataIndex: 'metric', width: 230, render: (v: string, r) => r.metric_name ? <Link to={`/concepts/${v}`}>{v} {r.metric_name}</Link> : v },
            { title: '参考阈值', dataIndex: 'threshold', width: 180, render: (v: string | null, r) => v ? <Tag color={v.startsWith('[') ? 'default' : 'gold'}>{v}</Tag> : <Tag>{r.threshold_ref || '—'}</Tag> },
          ]}
        />
      </Card>
      <Card size="small" title="良性解释（易混淆的正常行为）">
        <ul>{c.benign_explanations?.map((b, i) => <li key={i}>{b}</li>)}</ul>
      </Card>
    </>
  )
}
interface TypFeature { rowKey: number; feature?: string; metric?: string; metric_name?: string; threshold?: string | null; threshold_ref?: string }

// ---------------------------------------------------------------- Rule
function RuleView({ c }: { c: ConceptDetail }) {
  const logic = c.logic || c.logic_masked || ''
  const isRestricted = logic.includes('{t')
  return (
    <>
      <Card size="small" title="规则详情" style={{ marginBottom: 12 }}>
        <Descriptions column={1} size="small" bordered>
          <Descriptions.Item label="场景">{c.scenario}</Descriptions.Item>
          {c.effective_version && (
            <Descriptions.Item label="当日生效版本">
              <Tag color="purple" style={{ marginRight: 6 }}>{c.effective_version}</Tag>
              {c.effective_note ? <Text type="secondary">{c.effective_note}</Text> : '当前版本'}
            </Descriptions.Item>
          )}
          <Descriptions.Item label="逻辑">
            <code className="mono">{logic}</code>{' '}
            {isRestricted ? <Tag>阈值为受限信息（{c.id === 'R001' ? '示例' : ''}）</Tag> : <Tag color="gold">已按角色替换阈值</Tag>}
          </Descriptions.Item>
          <Descriptions.Item label="引用指标">
            {c.metric_ref_names?.map((m, i) => <span key={i}><Link to={`/concepts/${m.split(' ')[0]}`}><Tag color="geekblue">{m}</Tag></Link>{' '}</span>)}
          </Descriptions.Item>
          <Descriptions.Item label="覆盖手法">
            {c.typologies?.map((t) => <Link key={t} to={`/concepts/${t}`}><Tag color="purple">{t}</Tag></Link>)}
          </Descriptions.Item>
          <Descriptions.Item label="处置动作">
            <Link to={`/concepts/${c.action}`}><Tag color="red">{c.action} {c.action_name}</Tag></Link>
            <Text type="secondary">（仅描述，不执行）</Text>
          </Descriptions.Item>
          <Descriptions.Item label="设计理由">{c.rationale}</Descriptions.Item>
          <Descriptions.Item label="当前误报率（近30天，M017）">
            {c.fp_rate !== undefined && c.fp_rate !== null ? <b>{c.fp_rate}</b> : <Text type="secondary">由指标实时计算</Text>}
          </Descriptions.Item>
          {c.conflict_resolution && (
            <Descriptions.Item label="冲突消解">{c.conflict_resolution.with} — {c.conflict_resolution.resolution}</Descriptions.Item>
          )}
        </Descriptions>
        {c.fp_rate === null && c.fp_rate_metric && (
          <Alert style={{ marginTop: 8 }} type="warning" showIcon message={`误报率计算依赖指标 ${c.fp_rate_metric}，当前未命中数据。`} />
        )}
      </Card>
      {c.change_history && c.change_history.length > 0 && (
        <Card size="small" title="变更历史时间线">
          <Timeline
            items={c.change_history.map((h) => ({ color: 'blue', children: <><b>{h.version}</b>（{h.date}）：{h.change}</> }))}
          />
        </Card>
      )}
    </>
  )
}

// ---------------------------------------------------------------- Action
function ActionView({ c }: { c: ConceptDetail }) {
  return (
    <>
      <Alert type="warning" showIcon message="处置动作仅展示描述，界面不提供任何执行入口，也不进入实时决策链路。" style={{ marginBottom: 12 }} />
      <Card size="small" title="动作详情">
        <Descriptions column={1} size="small" bordered>
          <Descriptions.Item label="含义">{c.meaning}</Descriptions.Item>
          <Descriptions.Item label="极性"><Tag>{c.polarity}</Tag></Descriptions.Item>
          <Descriptions.Item label="参数">{(c.parameters || []).map((p, i) => <Tag key={i}>{p.name}({p.type})</Tag>)}</Descriptions.Item>
          <Descriptions.Item label="前置条件">{(c.preconditions || []).map((p, i) => <div key={i}>• {p}</div>)}</Descriptions.Item>
          <Descriptions.Item label="发起方">{c.roles?.proposer}</Descriptions.Item>
          <Descriptions.Item label="审批人">{c.roles?.approver}</Descriptions.Item>
          <Descriptions.Item label="复核">{c.roles?.reviewer}</Descriptions.Item>
          <Descriptions.Item label="副作用">{(c.side_effects || []).map((s, i) => <div key={i}>• {s}</div>)}</Descriptions.Item>
          <Descriptions.Item label="审计字段">{(c.audit_fields || []).map((a, i) => <Tag key={i}>{a}</Tag>)}</Descriptions.Item>
        </Descriptions>
      </Card>
    </>
  )
}

// ---------------------------------------------------------------- ObjectType
function ObjectView({ c }: { c: ConceptDetail }) {
  const props = c.properties || []
  const rels = c.relations || []
  return (
    <>
      <Card size="small" title="对象类型" style={{ marginBottom: 12 }}>
        <Descriptions column={2} size="small" bordered>
          <Descriptions.Item label="主键"><code>{c.primary_key}</code></Descriptions.Item>
          <Descriptions.Item label="承载表">{c.backing_table || <Tag color="orange">派生对象（未物化）</Tag>}</Descriptions.Item>
          <Descriptions.Item label="描述" span={2}>{c.description}</Descriptions.Item>
          {c.fibo_ref && <Descriptions.Item label="FIBO 对齐" span={2}><a href={c.fibo_ref} target="_blank" rel="noreferrer">{c.fibo_ref}</a></Descriptions.Item>}
        </Descriptions>
      </Card>

      <PolicyBlock title="实体解析策略（resolution）" data={c.resolution} />
      <PolicyBlock title="高频共享媒介降权（downweight）" data={c.downweight} />
      <PolicyBlock title="团伙检测口径（detection）" data={c.detection} />
      {c.materialized && <MaterializedCard m={c.materialized} />}

      <Card size="small" title="属性" style={{ marginBottom: 12 }}>
        <Table<ObjectProperty>
          size="small" pagination={false} rowKey="id" dataSource={props}
          columns={[
            { title: '属性', dataIndex: 'id' },
            { title: '名称', dataIndex: 'name' },
            { title: '类型', dataIndex: 'datatype', width: 110 },
            { title: '列', dataIndex: 'column', width: 140, render: (v: string) => <code>{v}</code> },
            {
              title: '敏感性', dataIndex: 'sensitivity', width: 110,
              render: (v: string | undefined) => v === 'pii' ? <Tag color="volcano">PII</Tag> : (v === 'restricted' ? <Tag color="gold">受限</Tag> : <Tag>公开</Tag>),
            },
          ]}
        />
        {props.some((p) => p.sensitivity === 'pii') && (
          <div style={{ marginTop: 8 }}>
            <Text type="secondary"><span className="pii">[PII已脱敏]</span> — 类型为 sensitivity: pii 的字段在样例数据中一律脱敏显示。</Text>
          </div>
        )}
      </Card>

      <Card size="small" title="关系与基数">
        <Table<ObjectRelation>
          size="small" pagination={false} rowKey="id" dataSource={rels}
          columns={[
            { title: '关系', dataIndex: 'id' },
            { title: '名称', dataIndex: 'name' },
            { title: '方向', dataIndex: 'direction', width: 80 },
            { title: '端', key: 'end', render: (_, r) => r.direction === 'out' ? <>{r.from} → <b>{r.to}</b> {r.to_name}</> : <>{r.from} {r.from_name} → <b>{r.to}</b></> },
            { title: '基数', dataIndex: 'cardinality', width: 130 },
          ]}
        />
      </Card>
    </>
  )
}

// ---------------------------------------------------------------- Policy
function PolicyView({ c }: { c: ConceptDetail }) {
  return (
    <Card size="small" title="制度内容">
      <pre className="mono" style={{ whiteSpace: 'pre-wrap' }}>{c.body}</pre>
    </Card>
  )
}

// ---------------------------------------------------------------- misc
function ChangeLog({ entries }: { entries: string[] }) {
  return (
    <Card size="small" title="变更记录" style={{ marginTop: 12 }}>
      <Timeline items={entries.map((e) => ({ color: 'gray', children: e }))} />
    </Card>
  )
}

// ---------------------------------------------------------------- materialized network objects
function PolicyBlock({ title, data }: { title: string; data?: Record<string, unknown> }) {
  if (!data || Object.keys(data).length === 0) return null
  return (
    <Card size="small" title={title} style={{ marginBottom: 12 }}>
      <Descriptions column={1} size="small" bordered>
        {Object.entries(data).map(([k, v]) => (
          <Descriptions.Item key={k} label={k}>
            {Array.isArray(v) ? v.join('、') : String(v)}
          </Descriptions.Item>
        ))}
      </Descriptions>
    </Card>
  )
}

function MaterializedCard({ m }: { m: Materialized }) {
  const isRing = m.type === 'ring'
  return (
    <Card size="small" title="物化结果（warehouse/build_network.py）" style={{ marginBottom: 12 }}
      extra={<Link to="/network">查看团伙图谱 →</Link>}>
      <Space wrap style={{ marginBottom: 8 }}>
        {isRing ? (
          <>
            <Tag color="red">团伙 {m.total}</Tag>
            <Tag>团伙账户 {m.account_total ?? 0}</Tag>
            <Tag color="orange">高频媒介（已降权）{m.high_frequency_media ?? 0}</Tag>
          </>
        ) : (
          <>
            <Tag>解析实体 {m.total}</Tag>
            <Tag color="blue">自动归并 {m.auto_merged ?? 0}</Tag>
            <Tag color="gold">人工复核候选 {m.review_candidates ?? 0}</Tag>
          </>
        )}
      </Space>
      {isRing ? (
        <Table<RingRow>
          size="small" rowKey="ring_id" pagination={false} dataSource={(m.samples as RingRow[]) || []}
          columns={[
            { title: '团伙', dataIndex: 'ring_id', width: 100 },
            { title: '账户', dataIndex: 'account_count', width: 70 },
            { title: '涉案', dataIndex: 'case_accounts', width: 70 },
            { title: '风险分', dataIndex: 'risk_score', width: 80, render: (v: number) => <b>{v}</b> },
            { title: '状态', dataIndex: 'status', width: 90, render: (v: string) => <Tag color={v === '已确认' ? 'red' : 'default'}>{v}</Tag> },
            { title: '摘要', dataIndex: 'summary' },
          ]}
        />
      ) : (
        <>
          <Table<ResolvedPersonRow>
            size="small" rowKey="resolved_id" pagination={false} dataSource={(m.samples as ResolvedPersonRow[]) || []}
            columns={[
              { title: '解析实体', dataIndex: 'resolved_id', width: 100 },
              { title: '客户号数', dataIndex: 'customer_count', width: 90 },
              { title: '置信度', dataIndex: 'confidence', width: 90, render: (v: number) => <b>{v}</b> },
              { title: '证据', dataIndex: 'evidence' },
            ]}
          />
          {(m.candidates || []).length > 0 && (
            <Table<MatchCandidate>
              size="small" rowKey="candidate_id" style={{ marginTop: 8 }} pagination={false}
              dataSource={m.candidates || []}
              columns={[
                { title: '候选', dataIndex: 'candidate_id', width: 90 },
                { title: '客户A', dataIndex: 'customer_a', width: 90 },
                { title: '客户B', dataIndex: 'customer_b', width: 90 },
                { title: '置信度', dataIndex: 'confidence', width: 80 },
                { title: '证据', dataIndex: 'evidence' },
                { title: '决策', dataIndex: 'decision', width: 110, render: (v: string) => <Tag color="gold">{v}</Tag> },
              ]}
            />
          )}
        </>
      )}
    </Card>
  )
}