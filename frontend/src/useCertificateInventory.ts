import { useCallback, useEffect, useRef, useState } from 'react'
import { readNodeAction, type ClusterNode, type NodeCert } from './api'
import { readCertificates } from './certificateExpiry'

type Snapshot = { nodeId: string; certificates: NodeCert[]; at: number }
export interface CertificateInventory {
  certificates: NodeCert[] | null; refreshedAt: number | null; refreshing: boolean;
  error: string | null; stale: boolean; refresh: () => Promise<void>
}

export default function useCertificateInventory(node: ClusterNode | undefined, active: boolean): CertificateInventory {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null)
  const [failure, setFailure] = useState<{ nodeId: string; message: string } | null>(null)
  const [reading, setReading] = useState<string | null>(null)
  const [now, setNow] = useState(Date.now)
  const pending = useRef<AbortController | null>(null)
  const nodeId = node?.id
  const online = node?.status === 'online'
  const rawAt = node?.metrics.certificate_inventory_at
  const telemetryAt = typeof rawAt === 'number' && Number.isFinite(rawAt) && rawAt > 0 ? rawAt : null
  const local = snapshot?.nodeId === nodeId ? snapshot : null
  const useLocal = local !== null && (telemetryAt === null || local.at > telemetryAt)
  const rawInventory = node?.metrics.certificates
  const certificates = useLocal ? local.certificates : Array.isArray(rawInventory) ? readCertificates(rawInventory) : null
  const refreshedAt = useLocal ? local.at : telemetryAt
  const telemetryError = typeof node?.metrics.certificate_inventory_error === 'string' ? node.metrics.certificate_inventory_error : null
  const error = failure && failure.nodeId === nodeId ? failure.message : useLocal ? null : telemetryError

  const refresh = useCallback(async () => {
    if (!nodeId || !online || pending.current) return
    const controller = new AbortController()
    pending.current = controller
    setReading(nodeId); setFailure(null)
    try {
      const raw: unknown = JSON.parse(await readNodeAction(nodeId, 'cert-list', controller.signal))
      if (!Array.isArray(raw)) throw new Error('Agent returned an invalid certificate inventory')
      if (!controller.signal.aborted) setSnapshot({ nodeId, certificates: readCertificates(raw), at: Date.now() / 1000 })
    } catch (e) {
      if (!controller.signal.aborted) setFailure({ nodeId, message: e instanceof Error ? e.message : String(e) })
    } finally {
      if (pending.current === controller) { pending.current = null; setReading(null) }
    }
  }, [nodeId, online])

  useEffect(() => {
    return () => { pending.current?.abort(); pending.current = null }
  }, [nodeId])

  useEffect(() => {
    if (!active || !nodeId || !online) return
    const check = () => {
      setNow(Date.now())
      if (refreshedAt === null || Date.now() / 1000 - refreshedAt >= 300) void refresh()
    }
    const initial = setTimeout(check, 0)
    const interval = setInterval(check, 30_000)
    return () => { clearTimeout(initial); clearInterval(interval) }
  }, [active, nodeId, online, refreshedAt, refresh])

  return { certificates, refreshedAt, refreshing: reading === nodeId, error, refresh,
    stale: !online || refreshedAt === null || now / 1000 - refreshedAt > 900 }
}
