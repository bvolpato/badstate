import { useMemo, useState } from "react";
import { labFacts } from "../src/pages";
import type { Lab, LabPoint } from "../src/types";

const W = 620, H = 560;
/** What each of the four needed orderings prevents. */
const WHY: Record<string, string> = {
  push_store_tail: "The new count can arrive before the item that it announces.",
  pop_load_tail: "The consumer can see the new count, and still read the old slot.",
  pop_store_head: "The slot can look free before the consumer has read it.",
  push_load_head: "The producer can see a free slot, and write before the read is over.",
};

/** The 64 choices as a cube with six dimensions. The Rust code next to it is the choice. */
export function Cube({ lab, code, claim }: { lab: Lab; code: string; claim: string }) {
  const { axes, strength, verdictOf, minimal, safe } = useMemo(() => labFacts(lab), [lab]);
  const strong = (axis: string) => lab.axes[axis][1];
  const spots = useMemo(() => {
    // The weights of the four needed orderings add up to zero, so the safe choices stay in the middle.
    const needed = [3, -3.4, 5.2, -4.8], spare = [1, -1];
    const pull = new Map(axes.map((axis) => [axis, (axis in WHY ? needed : spare).shift() ?? 0]));
    const weight = (point: LabPoint) => axes.reduce((sum, axis) => sum + (point.point[axis] === lab.axes[axis][1] ? pull.get(axis)! : 0), 0);
    const rows: LabPoint[][] = Array.from({ length: axes.length + 1 }, () => []);
    for (const point of lab.points) rows[strength(point)].push(point);
    const found = new Map<LabPoint, { x: number; y: number }>();
    rows.forEach((row, rank) => [...row].sort((a, b) => weight(a) - weight(b)).forEach((point, i) =>
      found.set(point, { x: W / 2 + (i - (row.length - 1) / 2) * 30, y: H - 34 - rank * ((H - 68) / 6) })));
    return found;
  }, [lab, axes, strength]);
  const links = useMemo(() => lab.points.flatMap((a, i) => lab.points.slice(i + 1)
    .filter((b) => axes.filter((axis) => a.point[axis] !== b.point[axis]).length === 1).map((b) => [a, b] as const)), [lab, axes]);
  const [chosen, setChosen] = useState<LabPoint>(minimal[0]);
  const [hover, setHover] = useState<LabPoint | null>(null);
  const shown = hover ?? chosen;
  const verdict = verdictOf(shown);
  const good = verdict === "holds";
  const missing = axes.filter((axis) => minimal[0].point[axis] === strong(axis) && shown.point[axis] !== strong(axis));
  const spare = axes.filter((axis) => minimal[0].point[axis] !== strong(axis) && shown.point[axis] === strong(axis));
  const flip = (axis: string) => {
    const value = lab.axes[axis].find((item) => item !== chosen.point[axis])!;
    setHover(null);
    setChosen(lab.points.find((point) => axes.every((item) => point.point[item] === (item === axis ? value : chosen.point[item])))!);
  };
  return (
    <div className="cube">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${lab.points.length} choices. ${safe.length} pass both checks.`} onMouseLeave={() => setHover(null)}>
        {links.map(([a, b], i) => {
          const p = spots.get(a)!, q = spots.get(b)!;
          const both = safe.includes(a) && safe.includes(b), near = a === shown || b === shown;
          return <line key={i} x1={p.x} y1={p.y} x2={q.x} y2={q.y} className={both ? "safe" : near ? "near" : ""} />;
        })}
        {lab.points.map((point, i) => {
          const { x, y } = spots.get(point)!, fine = safe.includes(point);
          return (
            <g key={i} onMouseEnter={() => setHover(point)} onClick={() => setChosen(point)} className={`${fine ? "fine" : ""} ${point === shown ? "now" : ""}`}>
              <circle cx={x} cy={y} r={15} className="hit" />
              {point === shown && <circle cx={x} cy={y} r={fine ? 15 : 12} className="ring" />}
              <circle cx={x} cy={y} r={fine ? 8 : 4.2} className="dot" />
            </g>
          );
        })}
      </svg>
      <div>
        <pre className="rust"><code>{code.split(/(self\.orders\.\w+)/).map((part, i) => {
          const axis = part.match(/^self\.orders\.(\w+)/)?.[1];
          if (!axis) return <span key={i}>{part}</span>;
          const value = shown.point[axis];
          return <button key={i} onClick={() => flip(axis)} className={`${value === strong(axis) ? "strong" : ""} ${missing.includes(axis) ? "missing" : ""}`}
            aria-label={`${axis}: ${value}. Change it.`}>{value}</button>;
        })}</code></pre>
        <div className={`verdict ${good ? "good" : ""}`} aria-live="polite">
          {good ? <p><b>No race within the bounds.</b> {spare.length === 0 && "This is the weakest passing choice in the table."}</p>
            : verdict === "refuted" ? <p><b>TLC and Loom both report a race.</b></p>
            : <p><b>No joint verdict.</b> Check the individual runs.</p>}
          {verdict === "refuted" && missing.map((axis) => <p key={axis}>{WHY[axis]}</p>)}
          {good && spare.length > 0 && <p>{spare.map((axis) => axis.replaceAll("_", " ")).join(" and ")} could be Relaxed.</p>}
        </div>
        <p className="note">Click an ordering to change it. <a href={claim}>Open the claim.</a></p>
      </div>
    </div>
  );
}
