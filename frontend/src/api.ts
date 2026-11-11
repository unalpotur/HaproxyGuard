export interface TopologyNode {
  id: string
  type: 'frontend' | 'backend' | 'server'
  label: string
  binds?: string[]
  balance?: string | null
  address?: string
  check?: boolean
}

export interface TopologyEdge {
  source: string
  target: string
  label: string
}

export interface TopologyGraph {
  nodes: TopologyNode[]
  edges: TopologyEdge[]
}

export interface Finding {
  rule_id: string
  severity: 'critical' | 'high' | 'medium' | 'low' | 'info'
  title: string
  detail: string
  category: string
  section: string | null
  line_number: number | null
  suggestion: string | null
  fixable: boolean
}

export interface AnalysisResult {
  findings: Finding[]
  summary: Record<string, number>
}

export interface AppliedFix {
  rule_id: string
  summary: string
  section: string | null
}

export interface Validation {
  ran: boolean
  ok: boolean
  message: string
}

export interface FixProposal {
  original_content: string
  proposed_content: string
  diff: string
  applied: AppliedFix[]
  skipped: string[]
  changed: boolean
  validation: Validation | null
  version_id: string | null
}

export interface CertificateInfo {
  subject_cn: string
  issuer_cn: string
  serial_number: string
  not_before: string
  not_after: string
  days_remaining: number
  expiry_status: 'expired' | 'critical' | 'warning' | 'ok'
  sans: string[]
  key_type: string
  key_bits: number | null
  signature_algorithm: string
  is_self_signed: boolean
  is_ca: boolean
  issues: string[]
}

export interface CertReference {
  path: string
  kind: string
  section: string | null
  line_number: number | null
}

export interface CertEntry {
  reference: CertReference
  readable: boolean
  error: string | null
  certificates: CertificateInfo[]
}

export interface CipherAssessment {
  section: string | null
  bind: string
  min_version: string | null
  max_version: string | null
  ciphers: string | null
  ciphersuites: string | null
  alpn: string | null
  grade: 'A' | 'B' | 'C' | 'F'
  issues: string[]
}

export interface SslReport {
  references: CertReference[]
  certificates: CertEntry[]
  ciphers: CipherAssessment[]
  alerts: string[]
  summary: Record<string, number>
}

export interface SecControlSpec {
  id: string
  name: string
  category: string
  description: string
  params: Record<string, unknown>
}

export interface SecPresetSpec {
  id: string
  name: string
  description: string
  controls: { id: string; params: Record<string, unknown> }[]
}

export interface SecurityCatalog {
  controls: SecControlSpec[]
  presets: SecPresetSpec[]
}

export interface GeneratedConfig {
  preset: string | null
  controls: { id: string; name: string; category: string; params: Record<string, unknown> }[]
  global_lines: string[]
  frontend_lines: string[]
  notes: string[]
  snippet: string
}

export interface ControlStatus {
  id: string
  name: string
  category: string
  present: boolean
  sections: string[]
  detail: string
}

export interface SecurityPosture {
  controls: ControlStatus[]
  present_count: number
  total: number
  score: number
  recommendations: string[]
}

export interface RootCause {
  title: string
  severity: string
  category: string
  evidence: string
}

export interface Recommendation {
  action: string
  rationale: string
  priority: string
}

export interface LogSummary {
  total_lines: number
  parsed: number
  error_rate: number
  status_classes: Record<string, number>
  slow_count: number
  slow_threshold_ms: number
  avg_response_ms: number | null
  backends_by_error: { backend: string; errors: number; total: number }[]
}

export interface AssistantReport {
  risk_score: number
  risk_level: 'low' | 'medium' | 'high' | 'critical'
  summary: string
  root_causes: RootCause[]
  recommendations: Recommendation[]
  log_summary: LogSummary | null
  used_llm: boolean
  llm_narrative: string | null
}

export interface ClusterNode {
  id: string
  name: string
  address: string
  labels: Record<string, string>
  status: 'online' | 'offline' | 'pending'
  enrolled_at: string
  last_seen: string | null
  agent_version: string | null
  haproxy_version: string | null
  config_hash: string | null
  pending_version: number | null
  applied_version: number | null
  metrics: Record<string, unknown>
  deploy_status: string
  service_status: string
  last_action_result: Record<string, unknown> | null
  ssh_host: string | null
}

export interface EnrollResponse {
  node: ClusterNode
  token: string
}

export interface ClusterDeployment {
  id: string
  node_id: string
  version: number
  config_hash: string
  status: string
  created_at: string
  message: string
  findings_summary: Record<string, number>
}

export interface DeployResult {
  deployments: ClusterDeployment[]
  skipped: string[]
}

export interface DeployCheck {
  file_refs: string[]
  provided: string[]
  missing: string[]
  warnings: string[]
  findings_summary: Record<string, number>
}

export interface ClusterOverview {
  total: number
  online: number
  offline: number
  pending: number
  pending_deploys: number
  haproxy_versions: Record<string, number>
  agent_versions: Record<string, number>
  distinct_config_hashes: number
}

export interface Alert {
  severity: string
  source: string
  title: string
  detail: string
  created_at: string
}

export interface AlertChannel {
  id: string
  name: string
  type: string
  url: string
  min_severity: string
}

export interface ChannelSendResult {
  channel_id: string
  name: string
  ok: boolean
  sent: number
  message: string
}

export interface DispatchResult {
  alerts: Alert[]
  results: ChannelSendResult[]
}

export interface Principal {
  name: string
  role: 'viewer' | 'operator' | 'admin'
}

export interface AuditEntry {
  id: number
  actor: string
  role: string
  action: string
  target: string | null
  status: string
  detail: string
  created_at: string
}

export interface ConfigVersion {
  id: string
  label: string
  message: string
  author: string
  created_at: string
  content_hash: string
  size: number
  parent_id: string | null
}

export interface VersionContent {
  version: ConfigVersion
  content: string
}

function getApiKey(): string | null {
  return localStorage.getItem('hg_api_key')
}

// Auth header for GET requests to RBAC-protected endpoints (audit, whoami,
// versions, …). Without it those return 401 when HG_ADMIN_KEY is set.
function authHeaders(extra: Record<string, string> = {}): Record<string, string> {
  const key = getApiKey()
  return key ? { ...extra, 'X-API-Key': key } : { ...extra }
}

async function responseError(res: Response, path: string): Promise<Error> {
  let detail: unknown
  try { detail = (await res.json()).detail } catch { /* Response may not be JSON. */ }
  return new Error(typeof detail === 'string' ? detail : `${path} failed: ${res.status}`)
}

async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const res = await fetch(path, { headers: authHeaders(), signal })
  if (!res.ok) throw await responseError(res, path)
  return res.json()
}

async function postJson<T>(path: string, body: unknown, signal?: AbortSignal): Promise<T> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  const key = getApiKey()
  if (key) headers['X-API-Key'] = key
  const res = await fetch(path, {
    method: 'POST',
    headers,
    body: JSON.stringify(body),
    signal,
  })
  if (!res.ok) throw await responseError(res, path)
  return res.json()
}

const post = <T>(path: string, content: string) => postJson<T>(path, { content })

export const loadLocalConfig = async (): Promise<{ path: string; content: string }> => {
  const res = await fetch('/api/local-config', { headers: authHeaders() })
  if (!res.ok) throw new Error(`No server config (HTTP ${res.status})`)
  return res.json()
}

export const fetchTopology = (content: string) => post<TopologyGraph>('/api/topology', content)
export const fetchAnalysis = (content: string) => post<AnalysisResult>('/api/analyze', content)

export const previewFixes = (content: string, rule_ids?: string[]) =>
  postJson<FixProposal>('/api/fix/preview', { content, rule_ids })

export const applyFixes = (content: string, rule_ids?: string[]) =>
  postJson<FixProposal>('/api/fix/apply', { content, rule_ids })

export const rollbackFix = (version_id: string) =>
  postJson<{ version_id: string; content: string; created_at: string }>(
    '/api/fix/rollback', { version_id },
  )

export const scanSsl = (content: string, read_files = false) =>
  postJson<SslReport>('/api/ssl/scan', { content, read_files })

export const analyzeCert = (pem: string) =>
  postJson<CertificateInfo[]>('/api/ssl/analyze-cert', { pem })

export const fetchSecurityCatalog = async (): Promise<SecurityCatalog> => {
  const res = await fetch('/api/security/catalog', { headers: authHeaders() })
  if (!res.ok) throw new Error(`/api/security/catalog failed: ${res.status}`)
  return res.json()
}

export const generateSecurity = (preset: string) =>
  postJson<GeneratedConfig>('/api/security/generate', { preset })

export const securityPosture = (content: string) =>
  postJson<SecurityPosture>('/api/security/posture', { content })

export const assistantStatus = async (): Promise<{ llm_available: boolean }> => {
  const res = await fetch('/api/assistant/status', { headers: authHeaders() })
  if (!res.ok) throw new Error(`/api/assistant/status failed: ${res.status}`)
  return res.json()
}

export const assistantAnalyze = (content: string, logs: string, use_llm: boolean,
  scope?: { nodeId?: string; includeMetrics: boolean }) =>
  postJson<AssistantReport>('/api/assistant/analyze', {
    content, logs: logs || null, use_llm,
    node_id: scope?.nodeId ?? null, include_metrics: scope?.includeMetrics ?? false,
  })

export const clusterNodes = async (): Promise<ClusterNode[]> => {
  const res = await fetch('/api/cluster/nodes', { headers: authHeaders() })
  if (!res.ok) throw new Error(`/api/cluster/nodes failed: ${res.status}`)
  return res.json()
}

export const clusterOverview = async (): Promise<ClusterOverview> => {
  const res = await fetch('/api/cluster/overview', { headers: authHeaders() })
  if (!res.ok) throw new Error(`/api/cluster/overview failed: ${res.status}`)
  return res.json()
}

export const clusterEnroll = (name: string, address: string, labels: Record<string, string>,
  sshHost?: string, sshUser?: string, sshPassword?: string, autoDeploy?: boolean, manageMode?: string) =>
  postJson<EnrollResponse>('/api/cluster/nodes',
    { name, address, labels, ssh_host: sshHost, ssh_user: sshUser, ssh_password: sshPassword, auto_deploy: autoDeploy, manage_mode: manageMode })

export const clusterDeploy = (content: string, node_ids: string[], validate_config: boolean,
  files: Record<string, string> = {}) =>
  postJson<DeployResult>('/api/cluster/deploy', { content, node_ids, validate_config, files })

export const clusterDeployCheck = (content: string, provided_files: string[]) =>
  postJson<DeployCheck>('/api/cluster/deploy/check', { content, provided_files })

export const clusterRollback = (nodeId: string) =>
  postJson<ClusterDeployment>(`/api/cluster/nodes/${nodeId}/rollback`, {})

export const clusterRemove = async (nodeId: string): Promise<void> => {
  const headers: Record<string, string> = {}
  const key = getApiKey()
  if (key) headers['X-API-Key'] = key
  const res = await fetch(`/api/cluster/nodes/${nodeId}`, { method: 'DELETE', headers })
  if (!res.ok) throw new Error(`delete failed: ${res.status}`)
}

export const alertsEvaluate = (content: string, logs: string, options?: { readCerts: boolean; certExpiryDays: number }) =>
  postJson<Alert[]>('/api/alerts/evaluate', { content, logs: logs || null,
    read_certs: options?.readCerts ?? false,
    thresholds: { cert_expiry_days: options?.certExpiryDays ?? 30 } })

export const alertsDispatch = (content: string, logs: string, options?: { readCerts: boolean; certExpiryDays: number }) =>
  postJson<DispatchResult>('/api/alerts/dispatch', { content, logs: logs || null,
    read_certs: options?.readCerts ?? false,
    thresholds: { cert_expiry_days: options?.certExpiryDays ?? 30 } })

export const alertChannels = () => getJson<AlertChannel[]>('/api/alerts/channels')

export const addAlertChannel = (name: string, type: string, url: string, min_severity: string) =>
  monitoringJson<AlertChannel>('/api/alerts/channels', 'POST', { name, type, url, min_severity })

export const removeAlertChannel = async (id: string): Promise<void> => {
  const res = await fetch(`/api/alerts/channels/${id}`, { method: 'DELETE', headers: authHeaders() })
  if (!res.ok) throw new Error(`delete failed: ${res.status}`)
}

export const whoami = () => getJson<Principal>('/api/auth/whoami')

export const auditLog = (limit = 200) => getJson<AuditEntry[]>(`/api/audit?limit=${limit}`)

export const listVersions = () => getJson<ConfigVersion[]>('/api/versions')

export const saveVersion = (content: string, label: string, message: string) =>
  postJson<ConfigVersion>('/api/versions', { content, label, message })

export const versionDiff = (a: string, b: string) =>
  getJson<{ a: string; b: string; diff: string }>(`/api/versions/diff?a=${a}&b=${b}`)

export const restoreVersion = (id: string) =>
  postJson<VersionContent>(`/api/versions/${id}/restore`, {})

// Simulate an agent check-in from the dashboard (dev/demo aid).
export const agentHeartbeat = (nodeId: string, token: string, body: unknown) =>
  fetch(`/api/agent/${nodeId}/heartbeat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify(body),
  }).then((r) => { if (!r.ok) throw new Error(`heartbeat failed: ${r.status}`); return r.json() })

export const nodeAction = (nodeId: string, actionType: string, params: Record<string, unknown> = {}) =>
  postJson<{ type: string; params: Record<string, unknown> }>(`/api/cluster/nodes/${nodeId}/action`, { type: actionType, params })

/** Read-only agent operations; never fall back to the control plane's files. */
const nodeReadQueue = new Map<string, Promise<string>>()

export function readNodeAction(nodeId: string, type: 'config-bundle' | 'cert-list', signal?: AbortSignal): Promise<string> {
  const previous = nodeReadQueue.get(nodeId) ?? Promise.resolve('')
  const current = previous.catch(() => '').then(() => performNodeRead(nodeId, type, signal))
  nodeReadQueue.set(nodeId, current)
  const cleanup = () => { if (nodeReadQueue.get(nodeId) === current) nodeReadQueue.delete(nodeId) }
  void current.then(cleanup, cleanup)
  return current
}

async function performNodeRead(nodeId: string, type: 'config-bundle' | 'cert-list', signal?: AbortSignal): Promise<string> {
  signal?.throwIfAborted()
  const path = `/api/cluster/nodes/${encodeURIComponent(nodeId)}`
  const queued = await postJson<{ after: number }>(`${path}/action`, { type, params: {} }, signal)
  const deadline = Date.now() + 75_000
  while (Date.now() < deadline) {
    signal?.throwIfAborted()
    const node = await getJson<ClusterNode>(path, signal)
    const result = node.last_action_result
    if (result?.type === type && Number(result._ts ?? 0) > queued.after) {
      if (!result.ok) throw new Error(String(result.error || `Server could not complete ${type}`))
      if (typeof result.output !== 'string') throw new Error('Server returned an invalid read result')
      return result.output
    }
    await new Promise(resolve => setTimeout(resolve, 1000))
  }
  throw new Error('Server did not respond within 75 seconds. Check the agent connection and try again.')
}

export function decodeBase64Text(value: string): string {
  return new TextDecoder('utf-8', { fatal: true }).decode(Uint8Array.from(atob(value), c => c.charCodeAt(0)))
}

export interface ConfigBundle { content: string; files: Record<string, string> }

export async function loadNodeConfig(nodeId: string, signal?: AbortSignal): Promise<ConfigBundle> {
  const bundle = JSON.parse(decodeBase64Text(await readNodeAction(nodeId, 'config-bundle', signal))) as
    { config: string; files?: Record<string, string> }
  if (typeof bundle.config !== 'string') throw new Error('Server returned an invalid config bundle')
  return { content: decodeBase64Text(bundle.config), files: bundle.files ?? {} }
}

export interface NodeCert {
  path: string
  subject_cn: string
  issuer_cn: string
  not_after: string
  days_remaining: number | null
  sans: string[]
}

export interface MonitoringSettings {
  enabled: boolean
  poll_interval_seconds: number
  failure_delay_seconds: number
  recovery_delay_seconds: number
  repeat_interval_seconds: number
  cert_expiry_days: number[]
  config_path: string
  read_local_certs: boolean
}

export interface MonitoringStatus {
  running: boolean
  last_run: string | null
  last_error: string | null
  active_incidents: number
  pending_deliveries: number
  smtp_configured: boolean
}

export interface MonitoringIncident {
  id: string
  fingerprint: string
  kind: string
  severity: string
  status: 'pending' | 'firing' | 'resolved'
  title: string
  detail: string
  node_id: string | null
  target: string
  first_seen: string
  last_seen: string
  resolved_at: string | null
  acknowledged: boolean
  acknowledged_by: string | null
}

export interface MonitoringSilenceInput {
  name: string
  node_id: string | null
  kind: string | null
  starts_at: string
  ends_at: string
}

export interface MonitoringSilence extends MonitoringSilenceInput {
  id: string
  created_by: string
}

export interface MonitoringDelivery {
  id: string
  incident_id: string
  channel_id: string
  event: string
  status: 'pending' | 'sending' | 'sent' | 'failed' | 'suppressed'
  attempts: number
  next_attempt: string
  created_at: string
  sent_at: string | null
  last_error: string | null
}

async function monitoringJson<T>(path: string, method: 'POST' | 'PUT' | 'DELETE', body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method,
    headers: authHeaders(body === undefined ? {} : { 'Content-Type': 'application/json' }),
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  })
  if (!res.ok) {
    let detail = ''
    try {
      const payload = await res.json() as { detail?: unknown }
      if (typeof payload.detail === 'string') detail = payload.detail
      else if (Array.isArray(payload.detail)) detail = payload.detail.map(item =>
        typeof item === 'object' && item !== null && 'msg' in item ? String(item.msg) : '').filter(Boolean).join('; ')
    } catch { /* Some reverse proxies return HTML error pages. */ }
    throw new Error(`${detail || 'Monitoring request failed'} (HTTP ${res.status})`)
  }
  return res.json()
}

export const monitoringSettings = () => getJson<MonitoringSettings>('/api/monitoring/settings')
export const saveMonitoringSettings = (body: MonitoringSettings) =>
  monitoringJson<MonitoringSettings>('/api/monitoring/settings', 'PUT', body)
export const monitoringStatus = () => getJson<MonitoringStatus>('/api/monitoring/status')
export const monitoringIncidents = (limit = 100) =>
  getJson<MonitoringIncident[]>(`/api/monitoring/incidents?limit=${limit}`)
export const acknowledgeIncident = (id: string, acknowledged: boolean) =>
  monitoringJson<MonitoringIncident>(`/api/monitoring/incidents/${encodeURIComponent(id)}/ack`, 'POST', { acknowledged })
export const monitoringSilences = () => getJson<MonitoringSilence[]>('/api/monitoring/silences')
export const addMonitoringSilence = (body: MonitoringSilenceInput) =>
  monitoringJson<MonitoringSilence>('/api/monitoring/silences', 'POST', body)
export const removeMonitoringSilence = (id: string) =>
  monitoringJson<{ removed: string }>(`/api/monitoring/silences/${encodeURIComponent(id)}`, 'DELETE')
export const monitoringDeliveries = (limit = 100) =>
  getJson<MonitoringDelivery[]>(`/api/monitoring/deliveries?limit=${limit}`)
