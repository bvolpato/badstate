import { useEffect, useState } from "react";
import { show } from "./data";
import type { Trace } from "./types";

const NAMES: Record<string, string> = { P: "Producer", C: "Consumer" };

/** A run, one step at a time: who did what, what changed, and what each step observed. */
export function TracePlayer({ trace, step, onStep }: {
  trace: Trace; step: number; onStep: (step: number) => void;
}) {
  const [playing, setPlaying] = useState(false);
  const last = trace.steps.length;
  useEffect(() => {
    if (!playing) return;
    const timer = setTimeout(() => (step < last ? onStep(step + 1) : setPlaying(false)), 1100);
    return () => clearTimeout(timer);
  }, [playing, step, last, onStep]);

  const actors = trace.actors.length ? trace.actors : ["system"];
  const lane = (actor: string) => Math.max(0, actors.indexOf(actor));
  const gap = Math.max(38, Math.min(88, 910 / last));
  const left = 96, top = 22, row = 44;
  const width = left + gap * last, height = top + row * actors.length + 26;
  const x = (index: number) => left + gap * (index - 1) + gap / 2;
  const y = (actor: string) => top + row * lane(actor) + row / 2;
  const current = trace.steps[step - 1];
  const before = trace.steps[step - 2];
  const bad = step === last && Boolean(trace.violated);

  return (
    <div className="player" tabIndex={0} onKeyDown={(event) => {
      if (event.key === "ArrowRight") onStep(Math.min(last, step + 1));
      if (event.key === "ArrowLeft") onStep(Math.max(1, step - 1));
    }}>
      <div className="lanes">
        <svg viewBox={`0 0 ${width} ${height}`} style={{ width }} role="img" aria-label="Steps of the run by actor">
          {actors.map((actor) => (
            <g key={actor}>
              <line x1={left} x2={width} y1={y(actor)} y2={y(actor)} className="lane" />
              <text x={4} y={y(actor) + 5} className="lane-name">{NAMES[actor] ?? actor}</text>
            </g>
          ))}
          {trace.steps.map((item) => item.source && item.source > 1 && item.actor !== trace.steps[item.source - 1].actor ? (
            <line key={`s${item.index}`} className={`observe ${item.index > step ? "later" : ""}`}
              x1={x(item.source)} y1={y(trace.steps[item.source - 1].actor)} x2={x(item.index)} y2={y(item.actor)}
              markerEnd="url(#observe)" />
          ) : null)}
          <defs>
            <marker id="observe" viewBox="0 0 8 8" refX="13" refY="4" markerWidth="7" markerHeight="7" orient="auto">
              <path d="M0 0.8L7.4 4L0 7.2z" className="observe-head" />
            </marker>
          </defs>
          {trace.steps.map((item) => {
            const start = item.action === "Init" && item.index === 1;
            const wrong = item.index === last && Boolean(trace.violated);
            return (
              <g key={item.index} className={`event ${item.index === step ? "now" : ""} ${item.index > step ? "later" : ""} ${wrong ? "wrong" : ""}`}
                onClick={() => onStep(item.index)}>
                <rect x={x(item.index) - gap / 2} y={top - 18} width={gap} height={height - top + 10} className="hit" />
                {start
                  ? <line x1={x(1)} x2={x(1)} y1={top} y2={top + row * actors.length} className="begin" />
                  : <circle cx={x(item.index)} cy={y(item.actor)} r={wrong ? 9 : 7} />}
                {wrong && <text x={x(item.index)} y={y(item.actor) + 4.5} textAnchor="middle" className="cross">✕</text>}
                <text x={x(item.index)} y={height - 6} textAnchor="middle" className="number">{item.index}</text>
              </g>
            );
          })}
        </svg>
      </div>
      <div className="controls">
        <button onClick={() => onStep(1)} aria-label="First step">⏮</button>
        <button onClick={() => onStep(Math.max(1, step - 1))} aria-label="Previous step">◀</button>
        <button onClick={() => { if (step === last) onStep(1); setPlaying(!playing); }}>{playing ? "pause" : "play"}</button>
        <button onClick={() => onStep(Math.min(last, step + 1))} aria-label="Next step">▶</button>
        <span className="where">step {step} of {last}</span>
      </div>
      <p className={`sentence ${bad ? "bad" : ""}`}>
        <b>{current.action}</b>{current.actor && <> by <b>{NAMES[current.actor] ?? current.actor}</b></>}.{" "}
        {current.text || (step === 1 ? "The start." : "")}
        {current.source && current.source > 1 ? <span className="faint"> It observes step {current.source}.</span> : null}
        {bad && <strong> This state breaks {trace.violated}.</strong>}
        {trace.loop_to && step === last ? <strong> From here the run repeats without end.</strong> : null}
      </p>
      <div className="story">
        <ol>
          {trace.steps.map((item) => (
            <li key={item.index} className={item.index === step ? "on" : item.index > step ? "later" : ""} onClick={() => onStep(item.index)}>
              {item.text || (item.index === 1 ? "The start." : item.action)}
            </li>
          ))}
        </ol>
        <table className="state">
          <tbody>
            {Object.entries(current.state).map(([key, value]) => {
              const changed = current.changed.includes(key);
              return (
                <tr key={key} className={changed ? "changed" : ""}>
                  <th>{key}</th>
                  <td>{changed && before && <span className="old">{show(before.state[key])}</span>}{show(value)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
