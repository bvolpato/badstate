import dagre from "@dagrejs/dagre";

export interface GraphNode { id: string; title: string; note?: string; tone?: string; icon?: string; href?: string }
export interface GraphEdge { from: string; to: string; label?: string }

/** A directed graph with automatic layout. Used for atlases, claims, and proofs. */
const FIT = 1040;

function arrange(nodes: GraphNode[], edges: GraphEdge[], direction: "LR" | "TB") {
  const graph = new dagre.graphlib.Graph({ multigraph: true });
  graph.setGraph({ rankdir: direction, nodesep: 26, ranksep: direction === "LR" ? 70 : 46, marginx: 8, marginy: 8 });
  graph.setDefaultEdgeLabel(() => ({}));
  for (const node of nodes) {
    const width = Math.max(96, Math.max(node.title.length * 8.2, (node.note?.length ?? 0) * 6.2) + 34);
    graph.setNode(node.id, { width, height: node.note ? 46 : 32 });
  }
  edges.forEach((edge, i) =>
    graph.setEdge(edge.from, edge.to, { width: (edge.label?.length ?? 0) * 5.8, height: edge.label ? 16 : 2, labelpos: "c" }, String(i)));
  dagre.layout(graph);
  return graph;
}

export function Graph({ nodes, edges, selected, onSelect, down }: {
  nodes: GraphNode[]; edges: GraphEdge[]; selected?: string; onSelect?: (id: string) => void; down?: boolean;
}) {
  const known = new Set(nodes.map((node) => node.id));
  const shown = edges.filter((edge) => known.has(edge.from) && known.has(edge.to));
  // Left to right reads best. A graph that is too wide for the page goes from top to bottom.
  let graph = arrange(nodes, shown, down ? "TB" : "LR");
  if ((graph.graph().width ?? 0) > FIT) graph = arrange(nodes, shown, "TB");
  const { width = 0, height = 0 } = graph.graph();
  return (
    <div className="graph">
      <svg viewBox={`0 0 ${width} ${height}`} style={{ width: Math.max(width, 1), maxWidth: width <= FIT * 1.15 ? "100%" : "none" }} role="img">
        <defs>
          <marker id="arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
            <path d="M0 0.8L7.4 4L0 7.2z" className="arrowhead" />
          </marker>
        </defs>
        {shown.map((edge, i) => {
          const { points, x, y } = graph.edge(edge.from, edge.to, String(i));
          const [first, ...rest] = points;
          const path = `M${first.x} ${first.y}` + rest.map((point: { x: number; y: number }) => `L${point.x} ${point.y}`).join("");
          return (
            <g key={i}>
              <path d={path} className="edge" markerEnd="url(#arrow)" />
              {edge.label && x !== undefined && (
                <text x={x} y={y! + 3} className="edge-label" textAnchor="middle">{edge.label}</text>
              )}
            </g>
          );
        })}
        {nodes.map((node) => {
          const { x, y, width: w, height: h } = graph.node(node.id);
          const body = (
            <g className={`node ${node.tone ?? ""} ${selected === node.id ? "selected" : ""} ${onSelect || node.href ? "active" : ""}`}
              onClick={() => onSelect?.(node.id)}>
              <rect x={x - w / 2} y={y - h / 2} width={w} height={h} rx={4} />
              {node.icon && <text x={x - w / 2 + 12} y={y + 4} className="node-icon">{node.icon}</text>}
              <text x={x + (node.icon ? 7 : 0)} y={node.note ? y - 3 : y + 5} textAnchor="middle">{node.title}</text>
              {node.note && <text x={x + (node.icon ? 7 : 0)} y={y + 14} textAnchor="middle" className="node-note">{node.note}</text>}
            </g>
          );
          return node.href ? <a key={node.id} href={node.href}>{body}</a> : <g key={node.id}>{body}</g>;
        })}
      </svg>
    </div>
  );
}
