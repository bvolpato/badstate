import dagre from "@dagrejs/dagre";
import { useState } from "react";
import type { ChartData, Check, Exhibit, Trace } from "./types";

interface Node { id: string; lines: string[]; note: string; tone: string; start: boolean; steps: number[] }
interface Edge { from: string; to: string; lines: string[]; steps: number[]; tone: string }

const clean = (text: string) => text.replace(/^"|"$/g, "").replace(/\s+/g, " ");
const short = (text: string, most: number) => (text.length > most ? `${text.slice(0, most - 1)}…` : text);

function wrap(text: string, most: number): string[] {
  const rows: string[] = [];
  for (const word of text.split(" ")) {
    const last = rows[rows.length - 1];
    if (last !== undefined && last.length + word.length < most) rows[rows.length - 1] = `${last} ${word}`;
    else rows.push(word);
  }
  return rows.slice(0, 4);
}

export function chartOfGraph(chart: ChartData): [Node[], Edge[]] {
  const nodes = chart.nodes.map((node) => ({
    id: node.id, start: node.start, steps: node.steps ?? [], tone: node.bad ? "bad" : node.start ? "start" : "plain",
    lines: Object.entries(node.values).map(([key, value]) => short(Object.keys(node.values).length > 1 ? `${key} = ${clean(value)}` : clean(value), 34)),
    note: node.states > 1 ? `${node.states.toLocaleString("en-US")} states` : "",
  }));
  const edges = chart.edges.map((edge) => ({
    from: edge.from, to: edge.to, steps: edge.steps ?? [], tone: edge.steps?.length ? "path" : "plain",
    lines: Object.keys(edge.actions).filter(Boolean).slice(0, 4),
  }));
  return [nodes, edges];
}

export function chartOfExhibit(exhibit: Exhibit): [Node[], Edge[]] {
  const nodes = exhibit.nodes.map((node) => ({
    id: node.id, lines: wrap(node.title || node.id, 24), note: short(node.note, 40), tone: node.tone, start: node.tone === "start", steps: [],
  }));
  const edges = exhibit.edges.map((edge) => ({ from: edge.from, to: edge.to, lines: edge.label ? wrap(edge.label, 22) : [], steps: [], tone: edge.tone }));
  return [nodes, edges];
}

/** Without a graph of all states, the counterexample alone is a chart. */
export function chartOfTrace(trace: Trace, check: Check): [Node[], Edge[]] | null {
  const by = check.chart?.by;
  if (!by) return null;
  const nodes = new Map<string, Node>(), edges = new Map<string, Edge>();
  let before = "";
  for (const step of trace.steps) {
    const lines = by.map((name) => short(`${name} = ${clean(JSON.stringify(step.state[name]) ?? "?")}`, 34));
    const id = JSON.stringify(by.map((name) => JSON.stringify(step.state[name])));
    const node = nodes.get(id) ?? { id, lines, note: "", tone: step.index === 1 ? "start" : "plain", start: step.index === 1, steps: [] };
    node.steps.push(step.index);
    nodes.set(id, node);
    if (before) {
      const key = `${before}>${id}`;
      const edge = edges.get(key) ?? { from: before, to: id, lines: [], steps: [], tone: "path" };
      edge.steps.push(step.index);
      if (!edge.lines.includes(step.action)) edge.lines.push(step.action);
      edges.set(key, edge);
    }
    before = id;
  }
  if (trace.violated && nodes.has(before)) nodes.get(before)!.tone = "bad";
  return [[...nodes.values()], [...edges.values()]];
}

const CHAR = 7.9, SMALL = 6.5;

export function StateChart({ nodes, edges, caption }: { nodes: Node[]; edges: Edge[]; caption?: string }) {
  const [focus, setFocus] = useState("");
  const loops = new Map<string, string[]>();
  for (const edge of edges) if (edge.from === edge.to) loops.set(edge.from, [...(loops.get(edge.from) ?? []), ...edge.lines]);
  const known = new Set(nodes.map((node) => node.id));
  const moves = edges.filter((edge) => edge.from !== edge.to && known.has(edge.from) && known.has(edge.to));
  const crowded = moves.length > 26;
  const loopText = (id: string) => (loops.get(id)?.length ? `↻ ${short(loops.get(id)!.join(", "), 30)}` : "");

  const layout = (direction: "TB" | "LR") => {
    const graph = new dagre.graphlib.Graph({ multigraph: true });
    graph.setGraph({ rankdir: direction, nodesep: 34, ranksep: direction === "TB" ? 46 : 60, marginx: 14, marginy: 22 });
    graph.setDefaultEdgeLabel(() => ({}));
    for (const node of nodes) {
      const extra = [node.note, loopText(node.id)].filter(Boolean);
      const width = Math.max(84, ...node.lines.map((line) => line.length * CHAR + 30), ...extra.map((line) => line.length * SMALL + 26));
      graph.setNode(node.id, { width, height: 18 + node.lines.length * 19 + extra.length * 16 });
    }
    moves.forEach((edge, i) => {
      const lines = crowded && edge.tone !== "path" ? [] : edge.lines;
      graph.setEdge(edge.from, edge.to, {
        width: Math.max(8, ...lines.map((line) => line.length * SMALL + 10)), height: Math.max(4, lines.length * 15), labelpos: "c",
      }, String(i));
    });
    dagre.layout(graph);
    return graph;
  };
  let graph = layout("TB");
  if ((graph.graph().height ?? 0) > 900 && (layout("LR").graph().width ?? 0) < 1100) graph = layout("LR");
  const { width = 0, height = 0 } = graph.graph();

  const near = (edge: Edge) => focus === edge.from || focus === edge.to;
  return (
    <figure className="statechart">
      <div className="scroll">
        <svg viewBox={`0 0 ${width} ${height}`} style={{ width, maxWidth: width < 1250 ? "100%" : "none" }} role="img" aria-label={caption ?? "Chart of states"}>
          <defs>
            {["plain", "path", "good", "muted"].map((tone) => (
              <marker key={tone} id={`tip-${tone}`} viewBox="0 0 8 8" refX="7" refY="4" markerWidth="11" markerHeight="11" markerUnits="userSpaceOnUse" orient="auto">
                <path d="M0 0.8L7.4 4L0 7.2z" className={`tip-head ${tone}`} />
              </marker>
            ))}
          </defs>
          {[...moves.entries()].sort((a, b) => Number(a[1].tone === "path") - Number(b[1].tone === "path")).map(([i, edge]) => {
            const tone = edge.tone === "bad" ? "path" : edge.tone;
            const place = graph.edge(edge.from, edge.to, String(i));
            const path = curve(place.points);
            const lines = crowded && tone !== "path" && !near(edge) ? [] : edge.lines;
            return (
              <g key={i} className={`move ${tone} ${focus && !near(edge) ? "dim" : ""}`}>
                <path d={path} markerEnd={`url(#tip-${["path", "good", "muted"].includes(tone) ? tone : "plain"})`} />
                {lines.map((line, row) => (
                  <text key={row} x={place.x} y={place.y! + 4 + (row - (lines.length - 1) / 2) * 15} textAnchor="middle">
                    {row === 0 && edge.steps.length > 0 ? `${edge.steps.join(", ")}. ` : ""}{line}
                  </text>
                ))}
              </g>
            );
          })}
          {nodes.map((node) => {
            const { x, y, width: w, height: h } = graph.node(node.id);
            const extra = [node.note, loopText(node.id)].filter(Boolean);
            const top = y - h / 2 + 22;
            return (
              <g key={node.id} className={`place ${node.tone} ${node.steps.length ? "walked" : ""}`} tabIndex={0}
                onMouseEnter={() => setFocus(node.id)} onMouseLeave={() => setFocus("")} onFocus={() => setFocus(node.id)} onBlur={() => setFocus("")}>
                <rect x={x - w / 2} y={y - h / 2} width={w} height={h} rx={12} />
                {node.lines.map((line, row) => <text key={row} x={x} y={top + row * 19} textAnchor="middle">{line}</text>)}
                {extra.map((line, row) => <text key={row} x={x} y={top + node.lines.length * 19 + row * 16 - 2} textAnchor="middle" className="place-note">{line}</text>)}
                {node.tone === "bad" && <g className="stamp"><circle cx={x + w / 2 - 2} cy={y - h / 2 + 2} r={11} /><text x={x + w / 2 - 2} y={y - h / 2 + 6.5} textAnchor="middle">✕</text></g>}
                {node.start && <g className="begin-mark"><circle cx={x - w / 2 + 2} cy={y - h / 2 + 2} r={10} /><text x={x - w / 2 + 2} y={y - h / 2 + 6} textAnchor="middle">▸</text></g>}
              </g>
            );
          })}
        </svg>
      </div>
      {caption && <figcaption>{caption}</figcaption>}
    </figure>
  );
}

/** A smooth line through the points of an edge. */
function curve(points: { x: number; y: number }[]): string {
  if (points.length < 3) return `M${points.map((point) => `${point.x} ${point.y}`).join("L")}`;
  let path = `M${points[0].x} ${points[0].y}`;
  for (let i = 1; i < points.length - 1; i++) {
    const mid = i < points.length - 2
      ? { x: (points[i].x + points[i + 1].x) / 2, y: (points[i].y + points[i + 1].y) / 2 }
      : points[i + 1];
    path += `Q${points[i].x} ${points[i].y} ${mid.x} ${mid.y}`;
  }
  return path;
}
