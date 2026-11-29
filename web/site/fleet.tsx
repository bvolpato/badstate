import { useMemo, useState } from "react";
import { seconds } from "../src/data";
import type { Run, RunAttempt } from "../src/types";

const W = 1240, LEFT = 64, LANE = 8, GAP = 14;

/** Each bar is one run of a job on one machine. */
export function Fleet({ run }: { run: Run }) {
  const [hover, setHover] = useState<RunAttempt | null>(null);
  const span = Math.max(0.001, run.ended - run.started);
  const x = (at: number) => LEFT + ((at - run.started) / span) * (W - LEFT);
  const { rows, height } = useMemo(() => {
    let top = 4;
    const rows = run.hosts.map((host) => {
      const lanes: RunAttempt[][] = [];
      for (const attempt of run.attempts.filter((item) => item.host === host)) {
        const free = lanes.find((items) => items[items.length - 1].started + items[items.length - 1].wall_ms / 1000 <= attempt.started);
        if (free) free.push(attempt); else lanes.push([attempt]);
      }
      const start = top;
      top += Math.max(2, lanes.length) * LANE + GAP;
      return { host, lanes, start, size: Math.max(2, lanes.length) * LANE };
    });
    return { rows, height: top };
  }, [run]);
  return (
    <div className="fleet">
      <div className="scroll">
        <svg viewBox={`0 0 ${W} ${height + 26}`} role="img" aria-label="Runs by machine over time" onMouseLeave={() => setHover(null)}>
          {rows.map((row) => (
            <g key={row.host}>
              <text x={0} y={row.start + row.size / 2 + 5}>{row.host}</text>
              <line x1={LEFT} x2={W} y1={row.start + row.size + GAP / 2} y2={row.start + row.size + GAP / 2} className="rule" />
              {row.lanes.map((items, i) => items.map((attempt) => (
                <rect key={attempt.id} x={x(attempt.started)} y={row.start + i * LANE} height={LANE - 2.4} rx={1.4}
                  width={Math.max(2.4, (attempt.wall_ms / 1000 / span) * (W - LEFT) - 1.2)}
                  className={`${attempt.verdict} ${hover?.job === attempt.job ? "same" : ""}`} onMouseEnter={() => setHover(attempt)} />
              )))}
            </g>
          ))}
          {[0, 0.25, 0.5, 0.75, 1].map((tick) => (
            <text key={tick} x={x(run.started + span * tick)} y={height + 20} textAnchor={tick === 0 ? "start" : tick === 1 ? "end" : "middle"} className="tick">{seconds(span * tick * 1000)}</text>
          ))}
        </svg>
      </div>
      <p className="key">{hover
        ? <><b>{hover.ref.split("/")[1]} {hover.check}</b>, {hover.variant}: {hover.verdict} in {seconds(hover.wall_ms)} on {hover.host}</>
        : <><i className="holds" /> holds <i className="refuted" /> refuted, as the claim predicts. Point at a bar to see the same job on another machine.</>}</p>
    </div>
  );
}
