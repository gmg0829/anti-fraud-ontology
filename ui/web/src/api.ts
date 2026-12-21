/// API client for the anti-fraud ontology UI.
// Role travels in the X-Role header; the backend enforces restricted-value filtering.

export type Role = 'analyst' | 'strategy_team'

let role: Role = 'analyst'

export const setRole = (r: Role) => { role = r }
export const getRole = () => role

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      'X-Role': role,
      ...(init?.headers || {}),
    },
  })
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`
    try {
      const b = await res.json()
      if (b.detail) msg = typeof b.detail === 'string' ? b.detail : JSON.stringify(b.detail)
    } catch { /* ignore */ }
    throw new ApiError(res.status, msg)
  }
  return res.json() as Promise<T>
}

export const api = {
  overview: () => request<Overview>('/api/overview'),
  concepts: (p: { type?: string; domain?: string; q?: string; asof?: string }) =>
    request<ConceptRow[]>('/api/concepts' + qs(p)),
  concept: (cid: string, asof?: string) =>
    request<ConceptDetail>('/api/concepts/' + encodeURIComponent(cid) + qs({ asof })),
  conceptByPage: (page: string) =>
    request<{ concept_id: string | null; kind: string | null }>('/api/concepts/by-page?page=' + encodeURIComponent(page)),
  runMetric: (mid: string, limit = 20) =>
    request<MetricRun>('/api/metrics/' + encodeURIComponent(mid) + '/run?limit=' + limit, { method: 'POST' }),
  graph: (p: { domain?: string; types?: string }) =>
    request<Graph>('/api/graph' + qs(p)),
  ask: (body: { q: string; role?: Role; compare_baseline?: boolean }) =>
    request<AskResult>('/api/ask', { method: 'POST', body: JSON.stringify(body) }),
  ciValidate: () => request<CiResult>('/api/ci/validate', { method: 'POST' }),
  gaps: () => request<Gap[]>('/api/gaps'),
  assignGap: (id: string, owner: string) =>
    request<{ id: string; owner: string }>('/api/gaps/' + encodeURIComponent(id) + '/assign', {
      method: 'POST', body: JSON.stringify({ owner }),
    }),
  drafts: () => request<Draft[]>('/api/drafts'),
  reviewReset: () => request<{ ok: boolean; reset: number }>('/api/review/reset', { method: 'POST' }),
  draftDecision: (id: string, action: 'approve' | 'reject' | 'revise', reviewer: string, note = '') =>
    request<DraftDecision>('/api/drafts/decision', {
      method: 'POST', body: JSON.stringify({ draft_id: id, action, reviewer, note }),
    }),
  evalReport: () => request<EvalReport>('/api/eval'),
  evalRun: () => request<EvalReport>('/api/eval/run', { method: 'POST' }),
  networkSummary: () => request<NetworkSummary>('/api/network/summary'),
  networkRings: () => request<RingRow[]>('/api/network/rings'),
  networkRing: (id: string) => request<RingDetail>('/api/network/rings/' + encodeURIComponent(id)),
  networkResolved: (limit = 50) => request<NetworkResolved>('/api/network/resolved?limit=' + limit),
  networkAccount: (aid: string) => request<AccountNetwork>('/api/network/account/' + encodeURIComponent(aid)),
}

function qs(p: Record<string, string | undefined>): string {
  const params = new URLSearchParams()
  for (const [k, v] of Object.entries(p)) if (v) params.set(k, v)
  const s = params.toString()
  return s ? '?' + s : ''
}

// ---------------------------------------------------------------- types
export interface DomainCard {
  id: string; name: string; subtitle?: string; description?: string
  owner?: string; version?: string
  counts: Record<string, number>; cert_rate: number; owners: string[]
}

export interface Health {
  retrieved: number; cited: number; citation_rate: number; gap_count: number
}

export interface RecentChange {
  id: string; name?: string; kind: string; type_label: string
  domain?: string; domain_name?: string; version?: string; owner?: string; recorded_at?: string
}

export interface Overview { domains: DomainCard[]; health: Health; recent_changes: RecentChange[] }

export interface ConceptRow {
  id: string; name?: string; kind: string; type_label: string
  domain?: string; domain_name?: string
  version?: string; certified: boolean; owner?: string
  valid_from?: string | null; valid_to?: string | null
}

export interface ConceptDetail extends ConceptRow {
  synonyms?: string[]
  definition?: string; grain?: string; window?: string; latency?: string; sql?: string
  change_log?: string[]; redefines?: { concept: string; other: string; reason: string }
  referenced_by_rules?: string[]; referenced_by_typologies?: string[]; tables?: string[]
  description?: string
  features?: TypologyFeature[]; benign_explanations?: string[]
  scenario?: string; metric_refs?: string[]; metric_ref_names?: string[]
  logic?: string; logic_masked?: string
  typologies?: string[]; action?: string; action_name?: string; rationale?: string
  fp_rate_metric?: string; fp_rate?: number | null
  conflict_resolution?: { with: string; resolution: string }
  change_history?: { version: string; date: string; change: string }[]
  effective_version?: string; effective_note?: string
  meaning?: string; polarity?: string
  parameters?: { name: string; type: string }[]
  preconditions?: string[]; roles?: Record<string, string>
  side_effects?: string[]; audit_fields?: string[]
  body?: string
  primary_key?: string; backing_table?: string | null; fibo_ref?: string; derived?: boolean
  properties?: ObjectProperty[]; relations?: ObjectRelation[]
  resolution?: Record<string, unknown>; downweight?: Record<string, unknown>
  detection?: Record<string, unknown>
  materialized?: Materialized
}

export interface ObjectProperty {
  id: string; name?: string; datatype?: string; column?: string
  sensitivity?: string; value?: string | null
}

export interface ObjectRelation {
  id: string; name?: string; direction: string
  from: string; to: string; cardinality?: string
  to_name?: string; from_name?: string
}

export interface TypologyFeature {
  feature?: string; metric?: string; metric_name?: string
  threshold_ref?: string; threshold?: string | null
}

export interface MetricRun {
  columns: string[]; total_rows: number; rows: Record<string, unknown>[]
  summary: { n: number; value_min?: number; value_max?: number; value_avg?: number; value_nonzero?: number }
}

export interface GraphNode { id: string; label: string; kind: string; domain: string; derived?: boolean }
export interface GraphEdge { source: string; target: string; label: string; etype: string }
export interface Graph { nodes: GraphNode[]; edges: GraphEdge[] }

export interface Citation { id: string; kind: string; title: string; domain?: string }

export interface AskResult {
  question: string; role: string; intent: string; text: string
  citations: Citation[]; sql: string[]; numbers: number[]; gaps: string[]
  baseline?: { text: string } | null
}

export interface CiResult {
  ok: boolean; errors: string[]; warnings: string[]
  counts: Record<string, number>; checked_at: string
}

export interface Gap { id: string; question: string; terms?: string[]; owner?: string }

export interface Draft {
  id: string; title: string; source: string; status: string
  body?: string; synonyms?: string[]; authority: number; updated?: string
}

export interface DraftDecision {
  draft_id: string; action: string; ok?: boolean; message: string; errors?: string[]; commit?: string
}

export interface EvalRow {
  id: string; cat: string; role: string; q: string
  onto_ok: boolean; onto_why: string[]; onto_answer?: string
  base_ok?: boolean; base_answer?: string
}

export interface EvalCategory { n: number; onto: number; base: number; onto_acc: number; base_acc: number }

export interface EvalReport {
  backend?: string; n?: number; with_ontology_acc?: number; baseline_acc?: number
  threshold_leaks_with_ontology?: number
  by_category?: Record<string, EvalCategory>
  retrieval_vs_citation?: Record<string, { retrieved: number; cited: number; citation_rate: number | null }>
  rows?: EvalRow[]
  error?: string
}

// ---------------------------------------------------------------- network (entity resolution + rings)
export interface SharedMedia {
  media_type: string; media_value: string; city?: string
  account_count: number; city_p99?: number
  high_frequency: boolean; weight_factor: number; flag_reason?: string
  member_accounts?: number
}

export interface NetworkSummary {
  ready?: boolean
  resolved_persons: number; auto_merged_persons: number; review_candidates: number
  rings: number; ring_accounts: number; high_frequency_media_count: number
  high_frequency_media: SharedMedia[]
}

export interface RingRow {
  ring_id: string; name: string
  account_count: number; device_count: number; ip_count: number
  case_accounts: number; risk_score: number; status: string
  summary: string; detected_at?: string
}

export interface RingMember {
  ring_id: string; account_id: string; customer_id: string
  shared_devices: number; shared_ips: number; case_count: number
}

export interface RingGraphNode { id: string; label: string; kind: 'account' | 'device' | 'ip' }
export interface RingGraphEdge { source: string; target: string; label: string }

export interface RingDetail extends RingRow {
  members: RingMember[]
  media: SharedMedia[]
  graph: { nodes: RingGraphNode[]; edges: RingGraphEdge[] }
}

export interface ResolvedMember { customer_id: string; confidence: number; evidence: string }

export interface ResolvedPersonRow {
  resolved_id: string; display_name: string; confidence: number; status: string
  evidence: string; customer_count: number; account_count: number
  members: ResolvedMember[]
}

export interface MatchCandidate {
  candidate_id: string; customer_a: string; customer_b: string
  confidence: number; evidence: string; decision: string
}

export interface NetworkResolved {
  resolved: ResolvedPersonRow[]
  review_candidates: MatchCandidate[]
}

export interface AccountNetwork {
  account_id: string; customer_id: string
  ring: { ring_id: string; name: string; risk_score: number; status: string; summary: string; account_count: number } | null
  resolved: { resolved_id: string; display_name: string; confidence: number; status: string; evidence: string; customer_count: number } | null
  shared_media: SharedMedia[]
}

export interface Materialized {
  type: 'resolved' | 'ring'
  total: number; auto_merged?: number; review_candidates?: number
  account_total?: number; high_frequency_media?: number
  samples?: (ResolvedPersonRow | RingRow)[]
  candidates?: MatchCandidate[]
}