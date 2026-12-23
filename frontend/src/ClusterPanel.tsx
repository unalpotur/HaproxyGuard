import ClusterOperations from './ClusterOperations'
import AgentUpdates from './AgentUpdates'
import { translate } from './i18n'
import { Fragment, useCallback, useEffect, useState, type CSSProperties } from 'react'
import {
  clusterNodes, clusterOverview, clusterEnroll, clusterDeploy, clusterDeployCheck,
  clusterRollback, clusterRemove, agentHeartbeat, nodeAction,
  type ClusterNode, type ClusterOverview, type NodeCert,
} from './api'

const shortPath = (p: string) => p.split('/').pop() || p

const STATUS_COLOR: Record<string, string> = {
  online: '#16a34a', offline: '#dc2626', pending: '#ca8a04',
}
const SVC_COLOR: Record<string, string> = {
  running: '#16a34a', stopped: '#ef4444', unknown: '#64748b',
}

// Days-remaining → colour and label, matching the SSL manager thresholds.
const certColor = (d: number | null) =>
  d == null ? '#64748b' : d < 0 || d <= 7 ? '#dc2626' : d <= 30 ? '#ea580c' : '#16a34a'
const certLabel = (d: number | null) =>
  d == null ? '?' : d < 0 ? `${-d} days overdue` : `${d} days`

// Pull the cert-list result out of a node's last_action_result (if fresh).
function nodeCerts(n: ClusterNode): NodeCert[] | null {
  const r = n.last_action_result
  if (!r || r.type !== 'cert-list') return null
  if (!r.ok) return null
  try { return JSON.parse(r.output as string) as NodeCert[] } catch { return null }
}

function parseLabels(s: string): Record<string, string> {
  const out: Record<string, string> = {}
  for (const part of s.split(',').map((p) => p.trim()).filter(Boolean)) {
    const [k, v] = part.split('=')
    if (k && v) out[k.trim()] = v.trim()
  }
  return out
}

export default function ClusterPanel({ config, bundleFiles = {}, onLoadConfig, certificateNodeId, sourceLabel }: {
  config: string; bundleFiles?: Record<string, string>; onLoadConfig?: (node: ClusterNode) => void;
  certificateNodeId?: string | null; sourceLabel: string
}) {
  const [nodes, setNodes] = useState<ClusterNode[]>([])
  const [overview, setOverview] = useState<ClusterOverview | null>(null)
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [tokens, setTokens] = useState<Record<string, string>>({})
  const [sshHost, setSshHost] = useState('')
  const [sshUser, setSshUser] = useState('')
  // Advanced (optional) fields
  const [name, setName] = useState('')
  const [address, setAddress] = useState('')
  const [labels, setLabels] = useState('')
  const [sshPass, setSshPass] = useState('')
  const [manageMode, setManageMode] = useState("auto")
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  // Per-node certificate panel: which node is expanded + the issue-cert form.
  const [certFor, setCertFor] = useState<string | null>(certificateNodeId ?? null)
  const [cDomains, setCDomains] = useState('')
  const [cEmail, setCEmail] = useState('')
  const [cPem, setCPem] = useState('')
  const [cDry, setCDry] = useState(true)
  const [cForce, setCForce] = useState(false)

  const refresh = useCallback(async () => {
    try {
      const [n, o] = await Promise.all([clusterNodes(), clusterOverview()])
      setNodes(n); setOverview(o); setError(null)
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }, [])

  useEffect(() => {
    const initial = setTimeout(() => void refresh(), 0)
    const t = setInterval(() => void refresh(), 5000)
    return () => { clearTimeout(initial); clearInterval(t) }
  }, [refresh])

  const guard = async (fn: () => Promise<void>) => {
    try { await fn(); await refresh() }
    catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }

  const enroll = () => guard(async () => {
    const host = sshHost.trim() || address.trim()
    if (!host) throw new Error('Enter an SSH host or IP address')
    // SSH host given => install the agent over SSH; name defaults to the host.
    const res = await clusterEnroll({
      name: name.trim() || host,
      address: address.trim() || host,
      labels: parseLabels(labels),
      sshHost: host,
      sshUser: sshUser.trim() || undefined,
      sshPassword: sshPass || undefined,
      autoDeploy: true,
      manageMode,
    })
    setTokens((t) => ({ ...t, [res.node.id]: res.token }))
    setName(''); setAddress(''); setSshHost(''); setSshUser(''); setSshPass(''); setLabels('')
    setNotice(`Enrolled ${res.node.name}. Token: ${res.token}`)
  })

  const toggle = (id: string) => setSelected((s) => {
    const next = new Set(s)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    return next
  })

  const deploy = () => guard(async () => {
    if (selected.size === 0) throw new Error('select at least one node')
    // Pre-deploy lint: which external files does the config need, do we have them?
    const check = await clusterDeployCheck(config, Object.keys(bundleFiles))
    if (check.missing.length) {
      const ok = window.confirm(
        'Missing dependencies:\n  ' +
        check.missing.join('\n  ') +
        "\n\nValidation will fail if target files are missing." +
        "\nFetch the source configuration first to include dependencies." +
        '\n\nContinue anyway?')
      if (!ok) { setNotice(translate("Deployment cancelled.")); return }
    }
    // Ship only the files this config actually references (incl. cert dirs).
    const filesToSend: Record<string, string> = {}
    for (const [p, b64] of Object.entries(bundleFiles)) {
      if (check.file_refs.some((ref) => p === ref || (ref.endsWith('/') && p.startsWith(ref))))
        filesToSend[p] = b64
    }
    const res = await clusterDeploy(config, [...selected], true, filesToSend)
    const nf = Object.keys(filesToSend).length
    setNotice(`Submitted to ${res.deployments.length} server(s). See deployment status below.` +
      (nf ? ` (+${nf} files: ${Object.keys(filesToSend).map(shortPath).join(', ')})` : '') +
      (res.skipped.length ? `, ${res.skipped.length} failed validation` : ''))
  })

  const checkIn = (id: string) => guard(async () => {
    const token = tokens[id]
    if (!token) throw new Error('token unknown (enroll in this session to simulate)')
    const node = nodes.find((n) => n.id === id)
    await agentHeartbeat(id, token, {
      agent_version: '1.0.0', haproxy_version: '2.8',
      config_version: node?.pending_version ?? null,
      config_hash: node?.pending_version ? `v${node.pending_version}` : 'init',
    })
  })

  const act = (id: string, actionType: string, params?: Record<string, unknown>) =>
    guard(async () => {
      await nodeAction(id, actionType, params ?? {})
      setNotice(`Action '${actionType}' queued — executes on next agent heartbeat`)
    })

  // Open the cert panel for a node and queue a cert-list refresh.
  const openCerts = (n: ClusterNode) => {
    setCertFor((cur) => (cur === n.id ? null : n.id))
    if (certFor !== n.id) void act(n.id, 'cert-list')
  }

  // Queue a Let's Encrypt issue/renew. dry_run is a real boolean.
  const issueCert = (n: ClusterNode) => guard(async () => {
    if (!cDomains.trim() || !cEmail.trim()) throw new Error('domain(s) and email required')
    await nodeAction(n.id, 'cert-issue', {
      domains: cDomains.trim(), email: cEmail.trim(),
      dry_run: cDry, force: cForce, pem_path: cPem.trim() || undefined,
    })
    setNotice(`cert-issue (${cDry ? 'dry-run' : 'live'}) queued for ${cDomains} — check the next heartbeat`)
  })

  const fetchConfig = (node: ClusterNode) => onLoadConfig?.(node)

  return (
    <div className="cluster-panel">
      {error && <p className="error">{error}</p>}
      {notice && <p className="notice">{notice}</p>}

      {overview && (
        <div className="cluster-overview">
          <span className="stat"><b>{overview.total}</b> {translate("nodes")}</span>
          <span className="stat on" data-count={overview.online}><b>{overview.online}</b> {translate("online")}</span>
          <span className="stat off" data-count={overview.offline}><b>{overview.offline}</b> {translate("offline")}</span>
          <span className="stat pend" data-count={overview.pending}><b>{overview.pending}</b> {translate("pending")}</span>
          <span className="stat"><b>{overview.pending_deploys}</b> {translate("deploys in flight")}</span>
          {overview.distinct_config_hashes > 1 &&
            <span className="stat drift">{translate("⚠ config drift (")}{overview.distinct_config_hashes})</span>}
        </div>
      )}

      <ClusterOperations nodes={nodes} content={config} files={bundleFiles} />
      <AgentUpdates nodes={nodes} />
      <div className="enroll-card">
        <div className="card-head">
          <h4>{translate("Add server")}</h4>
          <small>{translate("Verify the SSH host key before installing the agent.")}</small>
        </div>
        <div className="field-grid">
          <label className="fld"><span>{translate("SSH host")}</span>
            <input placeholder="192.168.1.10" value={sshHost} onChange={(e) => setSshHost(e.target.value)} /></label>
          <label className="fld"><span>{translate("SSH username")}</span>
            <input placeholder="root" value={sshUser} onChange={(e) => setSshUser(e.target.value)} /></label>
        </div>
        <details className="enroll-advanced">
          <summary>{translate("Advanced")}</summary>
          <div className="field-grid">
            <label className="fld"><span>{translate("Name")}</span>
              <input placeholder={sshHost.trim() || 'edge-1'} value={name} onChange={(e) => setName(e.target.value)} /></label>
            <label className="fld"><span>{translate("Address")}</span>
              <input placeholder={sshHost.trim() || '192.168.1.10'} value={address} onChange={(e) => setAddress(e.target.value)} /></label>
            <label className="fld"><span>{translate("Labels")}</span>
              <input placeholder="role=edge,env=prod" value={labels} onChange={(e) => setLabels(e.target.value)} /></label>
            <label className="fld"><span>{translate("SSH password (without a key)")}</span>
              <input type="password" placeholder="••••••" value={sshPass} onChange={(e) => setSshPass(e.target.value)} /></label>
            <label className="fld"><span>{translate("Mode")}</span>
              <select value={manageMode} onChange={(e) => setManageMode(e.target.value)}>
                <option value="auto">{translate("Auto detect")}</option>
                <option value="systemd">systemd</option>
                <option value="docker">docker</option>
              </select></label>
          </div>
        </details>
        <div className="enroll-foot">
          <button className="primary" onClick={enroll}>{translate("Add server")}</button>
        </div>
      </div>

      <div className="deploy-bar">
        <button className="primary" onClick={deploy} disabled={selected.size === 0 || !config.trim()}> {translate("⬆ Deploy editor config")}{selected.size > 0 ? ` → ${selected.size} node(s)` : ''}
        </button>
        <small>{translate("Source:")} <strong>{sourceLabel}</strong>{translate(". Validates with")} <code>haproxy -c</code>{translate(", then pushes this working copy to the checked deployment targets.")}</small>
      </div>

      <div className="node-wrap">
        <table className="node-table">
          <thead>
            <tr><th></th><th>{translate("Node")}</th><th>{translate("Status")}</th><th>{translate("Service")}</th><th>HAProxy</th><th>{translate("Config")}</th>
              <th>{translate("Ver")}</th><th>{translate("Actions")}</th></tr>
          </thead>
          <tbody>
            {nodes.length === 0 && <tr><td colSpan={8} className="empty">{translate("No nodes enrolled yet.")}</td></tr>}
            {nodes.map((n) => (
              <Fragment key={n.id}>
              <tr>
                <td><input type="checkbox" checked={selected.has(n.id)} onChange={() => toggle(n.id)} /></td>
                <td>
                  <strong>{n.name}</strong>
                  <small>{n.address}</small>
                  {Object.entries(n.labels).map(([k, v]) => (
                    <span key={k} className="label">{k}={v}</span>
                  ))}
                </td>
                <td><span className="badge" style={{ '--dot': STATUS_COLOR[n.status] } as CSSProperties}>{n.status}</span></td>
                <td><span className="badge" style={{ '--dot': SVC_COLOR[n.service_status] ?? '#64748b' } as CSSProperties}>{n.service_status}</span></td>
                <td>{n.haproxy_version ?? '—'}</td>
                <td><code>{n.config_hash ?? '—'}</code></td>
                <td>{n.applied_version ?? '–'} / {n.pending_version ?? '–'}
                  {n.latest_deployment && <div className={'hg-deploy '+n.latest_deployment.status}>
                    v{n.latest_deployment.version} · {n.latest_deployment.status}
                  </div>}
                </td>
                <td className="node-actions">
                  <span className="act-group">
                    <button className="ico" onClick={() => act(n.id, 'restart')} title={translate("Restart HAProxy")}>↻</button>
                    <button className="ico stop" onClick={() => act(n.id, 'stop')} title={translate("Stop HAProxy")}>■</button>
                    <button className="ico start" onClick={() => act(n.id, 'start')} title={translate("Start HAProxy")}>▶</button>
                  </span>
                  <button className={`ico${certFor === n.id ? ' on' : ''}`} onClick={() => openCerts(n)} title={translate("Manage certificates")}>TLS</button>
                  <button className="ico fetch" disabled={n.status !== 'online'} onClick={() => fetchConfig(n)} title={translate("Select this server and fetch its config into the workspace")}>{translate("Config")}</button>
                  {import.meta.env.DEV && tokens[n.id] &&
                    <button className="ico" onClick={() => checkIn(n.id)} title={translate("DEV ONLY: simulate an agent heartbeat with fake version info")}>{translate("sim")}</button>}
                  <button className="ico" onClick={() => guard(() => clusterRollback(n.id).then(() => undefined))} title={translate("Roll back to the previous config")}>↶</button>
                  <button className="ico danger" onClick={() => guard(() => clusterRemove(n.id))} title={translate("Remove node")}>✕</button>
                </td>
              </tr>
              {certFor === n.id && (
                <tr className="cert-row"><td colSpan={8}>
                  <CertView node={n} onIssue={() => issueCert(n)}
                    domains={cDomains} setDomains={setCDomains}
                    email={cEmail} setEmail={setCEmail}
                    pem={cPem} setPem={setCPem} dry={cDry} setDry={setCDry}
                    force={cForce} setForce={setCForce} />
                </td></tr>
              )}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

type CertViewProps = {
  node: ClusterNode
  onIssue: () => void
  domains: string; setDomains: (v: string) => void
  email: string; setEmail: (v: string) => void
  pem: string; setPem: (v: string) => void
  dry: boolean; setDry: (v: boolean) => void
  force: boolean; setForce: (v: boolean) => void
}

function CertView(p: CertViewProps) {
  const certs = nodeCerts(p.node)
  const r = p.node.last_action_result
  const failed = r && r.type === 'cert-list' && !r.ok
  const issueResult = r && r.type === 'cert-issue' ? r : null

  return (
    <div className="cert-view">
      <h4>{p.node.name} {translate("— certificates")}</h4>
      {issueResult && (
        <p className={issueResult.ok ? 'notice' : 'error'}>
          cert-issue {issueResult.ok ? '✓' : '✗'}: {String(issueResult.output ?? issueResult.error ?? '')}
        </p>
      )}
      {failed && <p className="error">{translate("cert-list failed:")} {String(r!.error ?? '')}</p>}
      {!certs && !failed && <p className="empty">{translate("Waiting for the next heartbeat. Requires agent 2.4.0 or later.")}</p>}

      {certs && certs.length > 0 && (
        <table className="cert-table">
          <thead><tr><th>{translate("Domain")}</th><th>SAN</th><th>{translate("Issuer")}</th><th>{translate("Expires")}</th><th>{translate("Remaining")}</th><th>{translate("File")}</th></tr></thead>
          <tbody>
            {certs.map((c) => (
              <tr key={c.path}>
                <td><strong>{c.subject_cn}</strong></td>
                <td><small>{c.sans.join(', ') || '—'}</small></td>
                <td>{c.issuer_cn}</td>
                <td>{c.not_after}</td>
                <td><span className="badge" style={{ '--dot': certColor(c.days_remaining) } as CSSProperties}>
                  {certLabel(c.days_remaining)}</span></td>
                <td><code>{shortPath(c.path)}</code></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {certs && certs.length === 0 && <p className="empty">{translate("No certificates found.")}</p>}

      <div className="cert-issue-form">
        <h5>{translate("Issue or renew with Let's Encrypt")}</h5>
        <div className="field-grid">
          <label className="fld"><span>{translate("Domain")}</span>
            <input placeholder="demo.example.com"
              value={p.domains} onChange={(e) => p.setDomains(e.target.value)} /></label>
          <label className="fld"><span>{translate("Email")}</span>
            <input placeholder="ops@example.com" value={p.email}
              onChange={(e) => p.setEmail(e.target.value)} /></label>
          <label className="fld"><span>{translate("PEM destination (optional)")}</span>
            <input placeholder="/etc/ssl/demo.example.com.pem" value={p.pem}
              onChange={(e) => p.setPem(e.target.value)} /></label>
        </div>
        <div className="cert-issue-foot">
          <label className="chk">
            <input type="checkbox" checked={p.dry} onChange={(e) => p.setDry(e.target.checked)} />
            <span>{translate("Test ACME without issuing a certificate")}</span>
          </label>
          <label className="chk">
            <input type="checkbox" checked={p.force} onChange={(e) => p.setForce(e.target.checked)} />
            <span>{translate("Force renewal before expiry")}</span>
          </label>
          <button className={p.dry ? '' : 'primary'} onClick={p.onIssue}>
            {p.dry ? translate("Run test") : translate("Issue certificate")}
          </button>
        </div>
        <small className="cert-hint"> {translate("Enter one domain per separate PEM file. Multiple domains share one SAN certificate. Default destination:")} <code>CERT_DIR/&lt;domain&gt;.pem</code>{translate(". Install Certbot and configure challenge routing first. On success the agent saves the chain and key and reloads HAProxy.")} </small>
      </div>
    </div>
  )
}
