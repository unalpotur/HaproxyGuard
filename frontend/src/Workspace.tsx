import PanelTools from './PanelTools'
import { translate } from './i18n'
import { Fleet, GettingStarted } from './GettingStarted'
import { useCallback, useEffect, useRef, useState } from 'react'
import { clusterNodes, fetchAnalysis, fetchTopology, loadLocalConfig, loadNodeConfig,
  type AnalysisResult, type TopologyGraph, type ClusterNode } from './api'
import TopologyView from './TopologyView'
import FindingsPanel from './FindingsPanel'
import FixBar from './FixBar'
import SslPanel from './SslPanel'
import SecurityPanel from './SecurityPanel'
import AssistantPanel from './AssistantPanel'
import ClusterPanel from './ClusterPanel'
import BuilderPanel from './BuilderPanel'
import AlertsPanel from './AlertsPanel'
import AuditPanel from './AuditPanel'
import VersionsPanel from './VersionsPanel'
import Dashboard from './Dashboard'
import CertificateExpiryPanel from './CertificateExpiryPanel'
import useCertificateInventory from './useCertificateInventory'
import type { CertificateFilter } from './certificateExpiry'
import './App.css'
import './workspace.css'

const SAMPLE = `frontend web
    bind *:80
    bind *:443 ssl crt /etc/haproxy/certs/site.pem ssl-min-ver TLSv1.2
    acl is_api path_beg /api
    use_backend api_servers if is_api
    default_backend web_servers

backend web_servers
    balance roundrobin
    option httpchk GET /healthz
    server web1 10.0.0.11:8080 check
    server web2 10.0.0.12:8080 check

backend api_servers
    server api1 10.0.1.11:9000 check
`

const SCREENS = [
  { id: 'dashboard', label: 'Overview', title: 'Server health', description: 'Cluster availability and HAProxy runtime metrics.', group: 'Observe', icon: 'activity' },
  { id: 'certificate-expiry', label: 'Certificate expiry', title: 'Certificate expiry', description: 'Track expiry dates and renewal deadlines for the selected server.', group: 'Observe', icon: 'lock' },
  { id: 'topology', label: 'Topology', title: 'Traffic topology', description: 'Follow each request from its frontend to its destination.', group: 'Observe', icon: 'flow' },
  { id: 'findings', label: 'Findings', title: 'Configuration findings', description: 'Review risks, preview changes and keep a rollback point.', group: 'Observe', icon: 'search' },
  { id: 'alerts', label: 'Alerts & channels', title: 'Alerts & channels', description: 'Evaluate risks and route notifications to your team.', group: 'Observe', icon: 'bell' },
  { id: 'builder', label: 'Configuration', title: 'Configuration builder', description: 'Build frontends, routing rules and backend pools.', group: 'Manage', icon: 'code' },
  { id: 'cluster', label: 'Cluster', title: 'Cluster & deployments', description: 'Manage hosts, deploy configurations and renew certificates.', group: 'Manage', icon: 'server' },
  { id: 'ssl', label: 'Certificates & TLS', title: 'Certificates & TLS', description: 'Check expiry, certificate chains and TLS settings.', group: 'Manage', icon: 'lock' },
  { id: 'versions', label: 'Versions', title: 'Configuration versions', description: 'Compare snapshots and restore a previous configuration.', group: 'Manage', icon: 'history' },
  { id: 'security', label: 'Security', title: 'Security posture', description: 'Inspect exposed controls and generate protection rules.', group: 'Protect', icon: 'shield' },
  { id: 'assistant', label: 'Assistant', title: 'Troubleshooting assistant', description: 'Connect configuration risks with logs and TLS findings.', group: 'Protect', icon: 'message' },
  { id: 'audit', label: 'Audit log', title: 'Audit log', description: 'Review recorded access decisions and operational changes.', group: 'Protect', icon: 'list' },
] as const
type Tab = typeof SCREENS[number]['id']
type Draft = { config: string; source: string; files: Record<string, string>; loaded: boolean }
const initialTarget = () => localStorage.getItem('hg_workspace_target') || 'manual'

const PATHS: Record<string, string> = {
  activity: 'M3 12h4l3-8 4 16 3-8h4',
  flow: 'M5 5h5v5H5zM15 14h5v5h-5zM5 14h5v5H5zM10 7.5h7.5V14M7.5 10v4',
  search: 'M10 17a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM15 15l6 6',
  bell: 'M5 17h14l-2-3V9a5 5 0 0 0-10 0v5zM10 21h4',
  code: 'm8 7-5 5 5 5m8-10 5 5-5 5m-3-14-2 18',
  server: 'M4 4h16v6H4zM4 14h16v6H4zM7 7h.01M7 17h.01M11 7h6M11 17h6',
  lock: 'M5 10h14v11H5zM8 10V6a4 4 0 0 1 8 0v4M12 14v3',
  history: 'M3 5v5h5M3 10a9 9 0 1 1 2 9M12 7v5l3 2',
  shield: 'm12 2 8 3v6c0 5-8 11-8 11S4 16 4 11V5zM8 12l3 3 5-6',
  message: 'M4 4h16v13H9l-5 4zM8 8h8M8 12h5',
  list: 'M8 5h12M8 12h12M8 19h12M3 5h.01M3 12h.01M3 19h.01',
  arrow: 'M4 12h16m-6-6 6 6-6 6',
  download: 'M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5',
  menu: 'M4 6h16M4 12h16M4 18h16',
  close: 'm6 6 12 12M6 18 18 6',
  key: 'M8 15a6 6 0 1 0 0-12 6 6 0 0 0 0 12zM12 13l8 8m-3-3 3-3',
}
export function Icon({ name, size = 18 }: { name: string; size?: number }) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={PATHS[name] ?? PATHS.list} /></svg>
}

export default function Workspace({ signOut }: { signOut?: () => void }) {
  const [target, setTarget] = useState(initialTarget)
  const [setup, setSetup] = useState(() => !signOut && !localStorage.getItem('hg_setup_done') && !localStorage.getItem('hg_api_key'))
  const [lastRefresh, setLastRefresh] = useState('')
  const [nodes, setNodes] = useState<ClusterNode[]>([])
  const [serverError, setServerError] = useState<string | null>(null)
  const [config, setConfig] = useState(() => initialTarget() === 'manual' ? SAMPLE : '')
  const [bundleFiles, setBundleFiles] = useState<Record<string, string>>({})
  const [loaded, setLoaded] = useState(() => initialTarget() === 'manual')
  const drafts = useRef<Record<string, Draft>>({})
  const activeTarget = useRef(target)
  const loading = useRef<AbortController | null>(null)
  const [certificateNodeId, setCertificateNodeId] = useState<string | null>(null)
  const [expiryFilter, setExpiryFilter] = useState<CertificateFilter>('all')
  const [logs, setLogs] = useState('')
  const [graph, setGraph] = useState<TopologyGraph | null>(null)
  const [analysis, setAnalysis] = useState<AnalysisResult | null>(null)
  const [tab, setTab] = useState<Tab>('dashboard')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<'analyze' | 'load' | null>(null)
  const [navOpen, setNavOpen] = useState(false)
  const [editorOpen, setEditorOpen] = useState<Partial<Record<Tab, boolean>>>({ alerts: false, topology: false })
  const [source, setSource] = useState(() => initialTarget() === 'manual' ? "Sample configuration" : "Configuration not loaded")
  const [analyzedConfig, setAnalyzedConfig] = useState<string | null>(null)
  const [updated, setUpdated] = useState<Date | null>(null)
  const [apiKey, setApiKey] = useState(() => localStorage.getItem('hg_api_key') ?? '')
  const [keyOpen, setKeyOpen] = useState(false)
  const [credentialRevision, setCredentialRevision] = useState(0)
  const request = useRef(0)
  const sidebar = useRef<HTMLElement>(null)
  const menuButton = useRef<HTMLButtonElement>(null)
  const configVersion = useRef(config)
  useEffect(() => { configVersion.current = config }, [config])
  const screen = SCREENS.find(s => s.id === tab)!
  const selectedNode = nodes.find(n => n.id === target)
  const certificateInventory = useCertificateInventory(selectedNode, tab === 'dashboard' || tab === 'certificate-expiry')
  const remote = target !== 'manual' && target !== 'control-plane'
  const scopeLabel = target === 'manual' ? translate("Manual working copy") : target === 'control-plane'
    ? translate("Control plane host") : selectedNode?.name ?? 'Unavailable server'
  const canLoad = target === 'control-plane' || selectedNode?.status === 'online'
  const isGlobal = ['dashboard', 'certificate-expiry', 'cluster', 'audit', 'versions'].includes(tab)
  const showEditor = !isGlobal && (editorOpen[tab] ?? true)
  const stale = analyzedConfig !== null && analyzedConfig !== config
  const counts = graph ? ['frontend', 'backend', 'server'].map(type => graph.nodes.filter(n => n.type === type).length) : null

  useEffect(() => {
    if (setup) return
    let cancelled = false
    const refresh = async () => {
      try {
        const list = await clusterNodes()
        if (!cancelled) { setNodes(list); setLastRefresh(new Date().toLocaleTimeString()); setServerError(null) }
      } catch (e) { if (!cancelled) setServerError(e instanceof Error ? e.message : String(e)) }
    }
    void refresh()
    const timer = setInterval(() => void refresh(), 5000)
    return () => { cancelled = true; clearInterval(timer) }
  }, [credentialRevision, setup])

  useEffect(() => () => { loading.current?.abort() }, [])

  const changeTarget = (next: string) => {
    if (next === activeTarget.current) return
    drafts.current[activeTarget.current] = { config, source, files: bundleFiles, loaded }
    loading.current?.abort(); request.current++
    activeTarget.current = next
    setTarget(next); localStorage.setItem('hg_workspace_target', next)
    const draft = drafts.current[next] ?? { config: '', source: 'Configuration not loaded', files: {}, loaded: false }
    configVersion.current = draft.config
    setConfig(draft.config); setSource(draft.source); setBundleFiles(draft.files); setLoaded(draft.loaded)
    setGraph(null); setAnalysis(null); setAnalyzedConfig(null); setUpdated(null)
    setLogs(''); setError(null); setBusy(null); setCertificateNodeId(null)
    setExpiryFilter('all')
  }

  useEffect(() => {
    const close = (e: KeyboardEvent) => { if (e.key === 'Escape') { setNavOpen(false); setKeyOpen(false); requestAnimationFrame(() => menuButton.current?.focus()) } }
    document.addEventListener('keydown', close)
    return () => document.removeEventListener('keydown', close)
  }, [])

  useEffect(() => {
    if (navOpen) sidebar.current?.querySelector<HTMLButtonElement>('button')?.focus()
  }, [navOpen])

  const analyze = useCallback(async (text: string) => {
    const [g, a] = await Promise.all([fetchTopology(text), fetchAnalysis(text)])
    return { g, a }
  }, [])

  const run = useCallback(async (override?: string, load = false, loadTarget = target) => {
    const id = ++request.current
    loading.current?.abort()
    const controller = new AbortController()
    loading.current = controller
    const before = configVersion.current
    setBusy(load ? 'load' : 'analyze'); setError(null)
    try {
      let text = override ?? configVersion.current
      let files = bundleFiles
      if (load) {
        if (loadTarget === 'manual') throw new Error('Select a server before loading its configuration.')
        const bundle = loadTarget === 'control-plane'
          ? { ...(await loadLocalConfig()), files: {} }
          : await loadNodeConfig(loadTarget, controller.signal)
        if (id !== request.current || activeTarget.current !== loadTarget) return
        text = bundle.content
        files = bundle.files
      }
      if (load && before !== configVersion.current) throw new Error('Configuration changed while loading. Load again to replace it.')
      if (id !== request.current) return
      if (load) {
        configVersion.current = text
        setBundleFiles(files)
        setConfig(text); setLoaded(true)
        setSource(`Loaded from ${loadTarget === 'control-plane' ? translate("control plane host") : nodes.find(n => n.id === loadTarget)?.name ?? loadTarget}`)
      }
      const { g, a } = await analyze(text)
      if (id !== request.current) return
      setGraph(g); setAnalysis(a); setAnalyzedConfig(text); setUpdated(new Date())
    } catch (e) { if (id === request.current) setError(e instanceof Error ? e.message : String(e)) }
    finally { if (id === request.current) setBusy(null) }
  }, [analyze, target, nodes, bundleFiles])

  const navigate = (next: Tab) => { setTab(next); setNavOpen(false); if (next === 'certificate-expiry') setExpiryFilter('all') }
  const edit = (text: string) => { configVersion.current = text; setConfig(text); setLoaded(true); setSource(`Edited · ${scopeLabel}`) }
  const changeAndAnalyze = (text: string) => { edit(text); void run(text) }
  const loadFromNode = (node: ClusterNode) => { changeTarget(node.id); void run(undefined, true, node.id) }

  return (
    <div className="guard-app" data-theme="dark">
      {setup && <GettingStarted currentKey={apiKey} save={key => {
        localStorage.setItem('hg_api_key', key)
        setApiKey(key); setCredentialRevision(n => n + 1)
      }} finish={(destination, id) => {
        localStorage.setItem('hg_setup_done', '1')
        setSetup(false)
        if (destination === 'sample') {
          changeTarget('manual')
          setEditorOpen(prev => ({ ...prev, topology: true }))
          navigate('topology')
        } else if (destination) {
          if (id) changeTarget(id)
          navigate(destination)
        }
      }} />}
      <a className="skip-link" href="#workspace">{translate("Skip to workspace")}</a>
      <aside ref={sidebar} className={`app-sidebar ${navOpen ? 'is-open' : ''}`} aria-label={translate("Workspace navigation")} onKeyDown={e => {
        if (e.key !== 'Tab' || !navOpen) return
        const buttons = Array.from(sidebar.current?.querySelectorAll<HTMLButtonElement>('button') ?? [])
        if (e.shiftKey && document.activeElement === buttons[0]) { e.preventDefault(); buttons.at(-1)?.focus() }
        if (!e.shiftKey && document.activeElement === buttons.at(-1)) { e.preventDefault(); buttons[0]?.focus() }
      }}>
        <div className="brand"><svg viewBox="0 0 32 32" width="30" height="30" fill="none" aria-hidden="true"><path d="m16 2 11 4v9c0 7-11 15-11 15S5 22 5 15V6z" stroke="currentColor" strokeWidth="1.5" /><path d="M10 12h5v9m0-5h7m-7-4h7" stroke="currentColor" strokeWidth="1.5" /></svg><div><strong>HAProxy Guard</strong><span>{translate("Infrastructure console")}</span></div><button className="mobile-close icon-button" aria-label={translate("Close navigation")} onClick={() => setNavOpen(false)}><Icon name="close" /></button></div>
        <div className="workspace-scope"><span className="scope-mark" /><div><strong>{scopeLabel}</strong><small>{selectedNode?.address ?? (target === 'manual' ? translate("No server selected") : translate("HAProxy workspace"))}</small></div></div>
        <nav>
          {['Observe', 'Manage', 'Protect'].map(group => <div className="nav-group" key={group}><p>{translate(group)}</p>{SCREENS.filter(s => s.group === group).map(s => <button key={s.id} onClick={() => navigate(s.id)} aria-current={tab === s.id ? 'page' : undefined}><Icon name={s.icon} /><span>{translate(s.label)}</span>{s.id === 'findings' && analysis && analysis.findings.length > 0 && <span className="nav-count">{analysis.findings.length}</span>}</button>)}</div>)}
        </nav>
        <PanelTools />
      </aside>
      {navOpen && <button className="nav-scrim" aria-label={translate("Close navigation")} onClick={() => setNavOpen(false)} />}
      <div className="app-content" inert={navOpen}>
        <header className="app-topbar">
          <button ref={menuButton} className="mobile-menu icon-button" onClick={() => setNavOpen(!navOpen)} aria-expanded={navOpen} aria-label={translate("Open navigation")}><Icon name="menu" /></button>
          <h1 className="workspace-title">{translate(screen.title)}</h1>
          {signOut ? <div className="topbar-tools"><button className="credential-button" onClick={signOut}>{translate("Sign out")}</button></div> : <div className="topbar-tools"><button className="credential-button" onClick={() => { setKeyOpen(false); setSetup(true) }}>{translate("Setup")}</button><div className="credentials"><button className="credential-button" onClick={() => setKeyOpen(!keyOpen)} aria-expanded={keyOpen}><Icon name="key" size={16} /><span>{apiKey ? translate("Access key set") : translate("Set access key")}</span></button>{keyOpen && <div className="credential-popover"><label htmlFor="api-key">{translate("API access key")}</label><input id="api-key" type="password" autoFocus autoComplete="off" placeholder="HG_ADMIN_KEY" value={apiKey} onChange={e => { const value = e.target.value; setApiKey(value); localStorage.setItem('hg_api_key', value) }} /><small>{translate("Saved in this browser. Used for protected API requests.")}</small><button onClick={() => { setKeyOpen(false); setCredentialRevision(n => n + 1) }}>{translate("Done")}</button></div>}</div></div>}
        </header>
        <main id="workspace" className="workspace-main">
          <div className="server-context">
            <div className="server-selector">
              <label htmlFor="workspace-server">{translate("HAProxy server")}</label>
              <select id="workspace-server" value={target} onChange={e => changeTarget(e.target.value)} aria-describedby="server-context-hint">
                <option value="manual">{translate("Manual working copy")}</option>
                <option value="control-plane">{translate("Control plane host")}</option>
                {nodes.map(node => <option key={node.id} value={node.id}>{node.name} · {node.address} · {translate(node.status)}</option>)}
                {remote && !selectedNode && <option value={target} disabled>{translate("Selected server unavailable")}</option>}
              </select>
            </div>
            <div className="server-context-details" id="server-context-hint" aria-live="polite">
              <strong>{tab === 'dashboard' ? translate("Server monitoring") : translate(source)}{selectedNode && <span className={`server-state ${translate(selectedNode.status)}`}>{translate(selectedNode.status)}</span>}</strong>
              <span>{tab === 'dashboard' ? translate("Select a server to inspect traffic and certificates.")
                : tab === 'cluster' ? translate("Fleet management · deployment targets are selected below.")
                : tab === 'audit' ? translate("Audit history covers all servers.")
                : tab === 'versions' ? translate("Saved versions are shared. Restore into this server’s working copy.")
                : tab === 'alerts' ? translate("Monitoring covers the fleet. Manual evaluation uses the selected working copy.")
                : tab === 'certificate-expiry' && selectedNode ? translate("Certificate dates come from this server’s agent. No config load is required.")
                : target === 'manual' ? translate("Choose a server or edit the working copy.")
                : selectedNode?.status === 'pending' ? translate("Waiting for the agent’s first connection.")
                : remote && selectedNode?.status !== 'online' ? translate("Agent unavailable. Previously loaded configuration remains a working copy.")
                : loaded ? null : translate("Load server config to inspect this server. No configuration has been loaded yet.")}</span>
              {serverError && <span className="server-list-error" role="status">{translate("Could not refresh server list:")} {serverError}</span>}
            </div>
            {tab !== 'certificate-expiry' && tab !== 'dashboard' && <div className="page-actions">{!isGlobal && <button className="secondary" onClick={() => setEditorOpen(previous => ({ ...previous, [tab]: !(previous[tab] ?? true) }))} aria-expanded={showEditor}><Icon name="code" size={16} />{showEditor ? translate("Hide config") : translate("Edit config")}</button>}{target !== 'manual' && <button className="secondary load-config" disabled={busy !== null || !canLoad} onClick={() => void run(undefined, true)}><Icon name="download" size={16} />{busy === 'load' ? `Loading ${scopeLabel}…` : translate("Load server config")}</button>}<button className="analyze-button" disabled={busy !== null || !config.trim()} onClick={() => void run()}><Icon name="search" size={16} />{busy === 'analyze' ? translate("Analyzing…") : translate("Analyze config")}</button></div>}
          </div>
          <div aria-live="polite" className="hg-outcomes">
            {nodes.map(n => {
              const d = n.latest_deployment
              if (!d || (d.status === 'applied' && tab !== 'cluster')) return null
              const state = d.status === 'failed' && d.message.startsWith('rolled back and verified') ? translate("rolled back") : d.status
              return <div key={d.id} className={'hg-deploy '+d.status}>
                <strong>{n.name} · {d.version ? 'v'+d.version : translate("Preflight")} · {state}</strong>
                <span>{d.status === 'pending' ? (n.status === 'online' ? translate("Waiting for agent confirmation") : translate("Waiting for the agent to reconnect")) : d.message}</span>
              </div>
            })}
          </div>
          {error && <div className="workspace-error" role="alert"><Icon name="shield" /><div><strong>{translate("Could not complete the request")}</strong><p>{error}</p></div><button onClick={() => void run()}>{translate("Retry analysis")}</button><button className="icon-button" aria-label={translate("Dismiss error")} onClick={() => setError(null)}><Icon name="close" /></button></div>}
          {tab === 'topology' && <div className="topology-summary"><div><span>{translate("Frontends")}</span><strong>{counts?.[0] ?? '—'}</strong></div><div><span>{translate("Backend pools")}</span><strong>{counts?.[1] ?? '—'}</strong></div><div><span>{translate("Servers")}</span><strong>{counts?.[2] ?? '—'}</strong></div><div className="analysis-status"><span>{translate("Configuration analysis")}</span><strong>{stale ? translate("Changes pending") : updated ? translate("Analyzed") : translate("Not analyzed")}</strong><small>{stale ? translate("Run analysis to update the graph") : updated ? `Updated ${updated.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}` : translate("Run analysis to discover routes")}</small></div></div>}
          <div className={`workbench ${showEditor ? 'with-editor' : ''} ${tab === 'topology' ? 'topology-workbench' : ''}`}>
            {showEditor && <section className="config-editor" aria-labelledby="config-title"><div className="editor-heading"><div><Icon name="code" size={16} /><h2 id="config-title">haproxy.cfg</h2></div><span>{source === 'Sample configuration' ? translate("Sample") : translate("Working copy")}</span></div><div className="code-area"><div className="line-numbers" aria-hidden="true">{config.split('\n').map((_, i) => <span key={i}>{i + 1}</span>)}</div><textarea aria-label={translate("HAProxy configuration")} spellCheck={false} value={config} onChange={e => edit(e.target.value)} placeholder={translate("Paste your HAProxy configuration…")} /></div><div className="editor-footer"><span>{translate("Plain text · UTF-8")}</span><span>{config.split('\n').length} {translate("lines")}</span></div></section>}
            <section className={`screen-panel screen-${tab}`} aria-label={translate(screen.title)} key={`${tab}-${target}-${credentialRevision}`} aria-busy={busy !== null}>
              {tab === 'topology' && <><div className="canvas-heading"><h2>{translate("Request path")}</h2><div className="canvas-legend"><span>{translate("Frontend")}</span><Icon name="arrow" size={14} /><span>{translate("Backend")}</span><Icon name="arrow" size={14} /><span>{translate("Server")}</span></div></div>{graph ? <TopologyView graph={graph} /> : <div className="topology-empty"><div className="path-preview" aria-hidden="true"><span>{translate("Frontend")}</span><Icon name="arrow" /><span>{translate("Backend")}</span><Icon name="arrow" /><span>{translate("Server")}</span></div><h3>{translate("Make your traffic path visible")}</h3><p>{translate("Analyze the sample configuration or load your server config to discover frontends, routing rules and backend servers.")}</p><button onClick={() => void run()} disabled={busy !== null || !config.trim()}>{translate("Analyze this configuration")}<Icon name="arrow" size={16} /></button><small>{translate("Configuration view · no live traffic data")}</small></div>}<div className="canvas-footer"><span>{translate("Config → frontend → backend → server")}</span><span>{stale ? translate("Graph reflects the previous analysis") : translate("Configuration topology")}</span></div></>}
              {tab === 'findings' && (analysis ? <><FixBar config={config} result={analysis} onContentChange={changeAndAnalyze} /><FindingsPanel result={analysis} /></> : <div className="panel-empty"><Icon name="search" size={28} /><h2>{translate("No analysis yet")}</h2><p>{translate("Analyze a configuration to review findings and available fixes.")}</p><button onClick={() => void run()} disabled={busy !== null || !config.trim()}>{translate("Analyze configuration")}</button></div>)}
              {tab === 'builder' && <BuilderPanel config={config} onApply={(text, go) => { changeAndAnalyze(text); if (go) navigate('cluster') }} />}
              {tab === 'ssl' && <SslPanel config={config} node={selectedNode} scopeLabel={scopeLabel} readServerFiles={target === 'control-plane'} onManageCertificates={selectedNode ? () => { setCertificateNodeId(selectedNode.id); navigate('cluster') } : undefined} />}
              {tab === 'security' && <SecurityPanel config={config} />}
              {tab === 'assistant' && <AssistantPanel config={config} nodeId={remote ? target : undefined} includeMetrics={target !== 'manual'} scopeLabel={scopeLabel} />}
              {tab === 'cluster' && <ClusterPanel config={config} bundleFiles={bundleFiles} onLoadConfig={loadFromNode} certificateNodeId={certificateNodeId} sourceLabel={scopeLabel} />}
              {tab === 'alerts' && <><details className="log-disclosure"><summary>{translate("Include access logs in this evaluation")} <span>{translate("Optional")}</span></summary><label htmlFor="alert-logs">{translate("HAProxy access logs")}</label><textarea id="alert-logs" className="log-input" value={logs} onChange={e => setLogs(e.target.value)} placeholder={translate("Paste HAProxy access logs…")} rows={5} /></details><AlertsPanel config={config} logs={logs || undefined} readServerFiles={target === 'control-plane'} /></>}
              {tab === 'audit' && <AuditPanel />}
              {tab === 'versions' && <VersionsPanel config={config} onRestore={changeAndAnalyze} />}
              {tab === 'dashboard' && <Fleet nodes={nodes} updated={lastRefresh} stale={!!serverError} select={changeTarget} inspect={id => { changeTarget(id); navigate('certificate-expiry') }} add={() => navigate('cluster')} />}
              {tab === 'dashboard' && target !== 'manual' && <Dashboard node={selectedNode} controlPlane={target === 'control-plane'} inventory={certificateInventory} onViewExpiry={filter => { navigate('certificate-expiry'); setExpiryFilter(filter) }} />}
              {tab === 'certificate-expiry' && <CertificateExpiryPanel node={selectedNode} inventory={certificateInventory} filter={expiryFilter} onFilterChange={setExpiryFilter} />}
            </section>
          </div>
        </main>
        <footer className="workspace-footer"><span>HAProxy Guard</span><span>{translate("Configuration changes are applied through the cluster agent.")}</span><span>{translate("Control plane / v0.1.0")}</span></footer>
      </div>
    </div>
  )
}
