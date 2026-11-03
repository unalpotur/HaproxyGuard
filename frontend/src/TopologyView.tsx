import { useMemo } from 'react'
import { ReactFlow, Background, Controls, type Node, type Edge, MarkerType, Position } from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import type { TopologyGraph } from './api'

const COLUMN_X: Record<string, number> = { frontend: 0, backend: 320, server: 640 }
const NODE_STYLE: Record<string, React.CSSProperties> = {
  frontend: { background: '#212023', color: '#f2f2f3', border: '1px solid #79ace9' },
  backend: { background: '#212023', color: '#f2f2f3', border: '1px solid #777782' },
  server: { background: '#1a191e', color: '#f2f2f3', border: '1px solid #48484e' },
}

function layout(graph: TopologyGraph): { nodes: Node[]; edges: Edge[] } {
  const counters: Record<string, number> = { frontend: 0, backend: 0, server: 0 }
  const nodes: Node[] = graph.nodes.map((n) => {
    const row = counters[n.type]++
    const sub =
      n.type === 'frontend' ? (n.binds ?? []).join(', ')
      : n.type === 'backend' ? (n.balance ? `balance: ${n.balance}` : '')
      : `${n.address ?? ''}${n.check ? ' ✓check' : ''}`
    return {
      id: n.id,
      position: { x: COLUMN_X[n.type], y: row * 90 + (n.type === 'server' ? 0 : 40) },
      data: {
        label: (
          <div>
            <strong>{n.label}</strong>
            {sub && <div style={{ fontSize: 12, color: '#b4b4bd', marginTop: 4 }}>{sub}</div>}
          </div>
        ),
      },
      style: { ...NODE_STYLE[n.type], borderRadius: 6, padding: 12, width: 220, fontSize: 13 },
      sourcePosition: Position.Right,
      targetPosition: Position.Left,
    }
  })
  const edges: Edge[] = graph.edges.map((e, i) => ({
    id: `e${i}`,
    source: e.source,
    target: e.target,
    label: e.label || undefined,
    animated: false,
    markerEnd: { type: MarkerType.ArrowClosed },
  }))
  return { nodes, edges }
}

export default function TopologyView({ graph }: { graph: TopologyGraph }) {
  const { nodes, edges } = useMemo(() => layout(graph), [graph])
  return (
    <div className="topology-canvas">
      <ReactFlow nodes={nodes} edges={edges} fitView colorMode="dark">
        <Background />
        <Controls />
      </ReactFlow>
    </div>
  )
}
