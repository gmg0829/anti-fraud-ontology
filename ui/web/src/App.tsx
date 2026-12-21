import { useEffect, useState } from 'react'
import { Link, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { Layout, Menu, Segmented, Tag, message } from 'antd'
import {
  AppstoreOutlined, ApartmentOutlined, AuditOutlined, BarChartOutlined,
  CommentOutlined, HomeOutlined, NodeIndexOutlined, SafetyCertificateOutlined,
} from '@ant-design/icons'
import { Role, getRole, setRole } from './api'
import Overview from './pages/Overview'
import Concepts from './pages/Concepts'
import ConceptDetail from './pages/ConceptDetail'
import GraphPage from './pages/GraphPage'
import NetworkPage from './pages/NetworkPage'
import AskPage from './pages/AskPage'
import GovernancePage from './pages/GovernancePage'
import EvalPage from './pages/EvalPage'

const { Sider, Header, Content, Footer } = Layout

export default function App() {
  const [role, setRoleState] = useState<Role>(getRole())
  const loc = useLocation()

  useEffect(() => {
    setRole(role)
  }, [role])

  const menuItems = [
    { key: '/', icon: <HomeOutlined />, label: <Link to="/">总览</Link> },
    { key: '/concepts', icon: <AppstoreOutlined />, label: <Link to="/concepts">概念浏览</Link> },
    { key: '/graph', icon: <ApartmentOutlined />, label: <Link to="/graph">关系图</Link> },
    { key: '/network', icon: <NodeIndexOutlined />, label: <Link to="/network">团伙图谱</Link> },
    { key: '/ask', icon: <CommentOutlined />, label: <Link to="/ask">策略分析助手</Link> },
    { key: '/governance', icon: <AuditOutlined />, label: <Link to="/governance">治理</Link> },
    { key: '/eval', icon: <BarChartOutlined />, label: <Link to="/eval">评估</Link> },
  ]
  const selected = menuItems
    .map((m) => m.key)
    .filter((k) => (k === '/' ? loc.pathname === '/' : loc.pathname === k || loc.pathname.startsWith(k + '/')))
    .sort((a, b) => b.length - a.length)[0] || '/'

  return (
    <Layout style={{ minHeight: '100vh' }}>
      <Sider theme="light" width={200}>
        <div style={{ padding: '16px 12px 8px', fontWeight: 600, fontSize: 14, color: '#1d5b9e' }}>
          <SafetyCertificateOutlined /> 反欺诈本体
        </div>
        <Menu mode="inline" selectedKeys={[selected]} items={menuItems} />
      </Sider>
      <Layout>
        <Header style={{ background: '#fff', borderBottom: '1px solid #f0f0f0', display: 'flex', alignItems: 'center', justifyContent: 'space-between', paddingInline: 20 }}>
          <div style={{ fontWeight: 500 }}>管理与问答界面</div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            <Tag color={role === 'strategy_team' ? 'gold' : 'blue'}>{role === 'strategy_team' ? '策略组' : '分析岗'}</Tag>
            <Segmented
              options={[
                { label: 'analyst 分析岗', value: 'analyst' },
                { label: 'strategy_team 策略组', value: 'strategy_team' },
              ]}
              value={role}
              onChange={(v) => setRoleState(v as Role)}
            />
          </div>
        </Header>
        <Content>
          <Routes>
            <Route path="/" element={<Overview />} />
            <Route path="/concepts" element={<Concepts />} />
            <Route path="/concepts/:cid" element={<ConceptDetail />} />
            <Route path="/graph" element={<GraphPage />} />
            <Route path="/network" element={<NetworkPage />} />
            <Route path="/ask" element={<AskPage />} />
            <Route path="/governance" element={<GovernancePage />} />
            <Route path="/eval" element={<EvalPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Content>
        <Footer style={{ textAlign: 'center', color: '#999', fontSize: 12, padding: '12px 0' }}>
          合成数据 · 仅展示，不执行任何处置动作 · 不推送远端
        </Footer>
      </Layout>
    </Layout>
  )
}

export { message }