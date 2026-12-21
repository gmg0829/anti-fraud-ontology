import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, Checkbox, Empty, Select, Space, Spin, message } from 'antd'
import cytoscape from 'cytoscape'
import type { Core, ElementDefinition } from 'cytoscape'
import { api, Graph } from '../api'

const KIND_COLOR: Record<string, string> = {
  Metric: '#1d5b9e', Typology: '#7c4d9e', Rule: '#c0392b',
  ActionType: '#b8860b', ObjectType: '#2e8b57', Policy: '#8c8c8c',
}
const KIND_LABEL: Record<string, string> = {
  Metric: '指标', Typology: '手法', Rule: '规则', ActionType: '动作', ObjectType: '对象类型', Policy: '政策',
}
const ALL_TYPES = ['Metric', 'Typology', 'Rule', 'ActionType']

export default function GraphPage() {
  const ref = useRef<HTMLDivElement>(null)
  const cyRef = useRef<Core | null>(null)
  const navigate = useNavigate()
  const [data, setData] = useState<Graph | null>(null)
  const [loading, setLoading] = useState(false)
  const [domain, setDomain] = useState('')
  const [types, setTypes] = useState<string[]>(ALL_TYPES)

  useEffect(() => {
    if (types.length === 0) {
      setData({ nodes: [], edges: [] })
      return
    }
    let stale = false
    setLoading(true)
    api.graph({ domain: domain || undefined, types: types.join(',') })
      .then((d) => { if (!stale) setData(d) })
      .catch((e) => { if (!stale) message.error(String(e)) })
      .finally(() => { if (!stale) setLoading(false) })
    return () => { stale = true }
  }, [domain, types])

  const elements: ElementDefinition[] = useMemo(() => {
    if (!data) return []
    const nodes: ElementDefinition[] = (data.nodes || []).map((n) => ({
      data: {
        id: n.id, label: n.label,
        color: n.kind === 'ObjectType' && n.derived ? '#e67e22' : KIND_COLOR[n.kind] || '#999',
        kind: n.kind,
      },
    }))
    const nodeIds = new Set(nodes.map((n) => String(n.data.id)))
    // Defensive: never feed Cytoscape an edge whose endpoint was filtered out.
    const edges: ElementDefinition[] = (data.edges || [])
      .filter((e) => nodeIds.has(e.source) && nodeIds.has(e.target))
      .map((e, i) => ({
        data: { id: `e${i}`, source: e.source, target: e.target, label: e.label, etype: e.etype },
      }))
    return [...nodes, ...edges]
  }, [data])

  useEffect(() => {
    // Always tear down the previous instance first, even when the new filter
    // yields zero elements — otherwise the stale graph stays on screen.
    if (cyRef.current) {
      cyRef.current.destroy()
      cyRef.current = null
    }
    if (!ref.current || elements.length === 0) return
    const cy: Core = cytoscape({
      container: ref.current,
      elements,
      layout: { name: 'cose', animate: false, padding: 30, nodeRepulsion: 8000, idealEdgeLength: 90 },
      style: [
        {
          selector: 'node',
          style: {
            'background-color': 'data(color)',
            label: 'data(label)',
            'font-size': 10, color: '#333', 'text-wrap': 'ellipsis', 'text-max-width': '120px',
            width: 60, height: 60,
            'border-width': 1, 'border-color': '#bbb',
          },
        },
        {
          selector: 'edge',
          style: {
            width: 1.4, 'line-color': '#b7c3d0',
            'curve-style': 'bezier', 'target-arrow-shape': 'triangle', 'target-arrow-color': '#b7c3d0',
            label: 'data(label)', 'font-size': 8, color: '#777', 'text-rotation': 'autorotate',
          },
        },
      ],
    })
    // Distinguish a real click from the mouseup that ends a node drag.
    let dragged = false
    cy.on('grab', 'node', () => { dragged = false })
    cy.on('drag', 'node', () => { dragged = true })
    cy.on('tap', 'node', (evt) => {
      if (dragged) { dragged = false; return }
      const id = evt.target.id()
      navigate(`/concepts/${id}`)
    })
    cyRef.current = cy
    return () => { cyRef.current?.destroy(); cyRef.current = null }
  }, [elements, navigate])

  if (!data) return <div className="page"><Spin /></div>

  return (
    <div className="page">
      <Space wrap style={{ marginBottom: 10 }}>
        <Select allowClear placeholder="全部域" style={{ width: 170 }} value={domain || undefined}
          onChange={(v) => setDomain(v || '')}
          options={[
            { value: 'common', label: '公共域' },
            { value: 'telecom-fraud', label: '电信网络诈骗域' },
            { value: 'marketing', label: '营销域' },
          ]} />
        <Checkbox.Group
          value={types}
          onChange={(v) => setTypes(v as string[])}
          options={ALL_TYPES.concat(['ObjectType']).map((t) => ({ label: KIND_LABEL[t], value: t }))}
        />
        <Button size="small" onClick={() => cyRef.current?.layout({ name: 'cose' }).run()}>重新布局</Button>
      </Space>
      <Spin spinning={loading}>
        <div ref={ref} style={{ height: 'calc(100vh - 220px)', border: '1px solid #eee', borderRadius: 8, background: '#fbfcfe' }}>
          {elements.length === 0 && <Empty style={{ marginTop: 80 }} description="没有可显示的节点，请调整筛选" />}
        </div>
      </Spin>
      <div style={{ marginTop: 8 }}>
        <Space wrap size={12}>
          {Object.entries(KIND_LABEL).map(([k, v]) => <span key={k}><span style={{ display: 'inline-block', width: 10, height: 10, background: KIND_COLOR[k], borderRadius: '50%', marginRight: 4 }} />{v}</span>)}
          <span><span style={{ display: 'inline-block', width: 10, height: 10, background: '#e67e22', borderRadius: '50%', marginRight: 4 }} />解析实体/团伙（派生对象，已物化）</span>
        </Space>
      </div>
    </div>
  )
}