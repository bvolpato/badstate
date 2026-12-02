import { useEffect, useRef, useState } from "react";
import { show } from "./data";
import { Prose } from "./parts";
import type { Trace } from "./types";

interface Change { path: string; before?: string; after: string; list?: boolean }

const isMap = (value: unknown): value is Record<string, unknown> =>
  Boolean(value) && typeof value === "object" && !Array.isArray(value);
const brief = (value: unknown) => {
  const text = show(value);
  return text.length > 64 ? `${text.slice(0, 63)}…` : text;
};

/** What a step changed, down to the smallest part that differs. */
function changesOf(before: unknown, after: unknown, path: string, found: Change[]): void {
  if (JSON.stringify(before) === JSON.stringify(after)) return;
  if (isMap(before) && isMap(after)) {
    for (const key of new Set([...Object.keys(before), ...Object.keys(after)]))
      changesOf(before[key], after[key], path ? `${path}.${key}` : key, found);
    return;
  }
  if (Array.isArray(before) && Array.isArray(after)) {
    // Say what came and what went. A whole list, two times, hides that.
    const rest = after.map((item) => JSON.stringify(item)), gone: unknown[] = [];
    for (const item of before) {
      const at = rest.indexOf(JSON.stringify(item));
      if (at < 0) gone.push(item); else rest.splice(at, 1);
    }
    const parts = [...gone.map((item) => `− ${brief(item)}`), ...rest.map((item) => `+ ${brief(JSON.parse(item))}`)];
    if (parts.length > 0 && parts.length <= 3) {
      found.push({ path, after: parts.join("  "), list: true });
      return;
    }
  }
  if (after === undefined) found.push({ path, before: brief(before), after: "gone" });
  else found.push({ path, before: before === undefined ? undefined : brief(before), after: brief(after) });
}

/** A run from top to bottom. Each actor has a lane, and each step says what happened and what changed. */
export function Storyline({ trace, step, onStep }: { trace: Trace; step: number; onStep: (step: number) => void }) {
  const [open, setOpen] = useState(0);
  const actors = trace.actors.length ? trace.actors : [...new Set(trace.steps.map((item) => item.actor).filter(Boolean))];
  const lanes = actors.length ? actors : ["the system"];
  const last = trace.steps.length;
  return (
    <ol className="storyline" style={{ "--lanes": lanes.length } as React.CSSProperties}>
      <li className="lane-heads" aria-hidden>
        <span className="rails">{lanes.map((actor, lane) => <i key={actor} style={{ gridColumn: lane + 1 }} />)}</span>
        <span className="who">{lanes.map((actor, lane) => <span key={actor}><b>{lane + 1}</b> {actor}</span>)}</span>
      </li>
      {trace.steps.map((item, i) => {
        const before = trace.steps[i - 1]?.state ?? {};
        const found: Change[] = [];
        if (i > 0) for (const key of new Set([...Object.keys(before), ...Object.keys(item.state)]))
          changesOf(before[key], item.state[key], key, found);
        const bad = item.index === last && Boolean(trace.violated);
        const lane = Math.max(0, lanes.indexOf(item.actor));
        return (
          <li key={item.index} className={`beat ${item.index === step ? "now" : ""} ${bad ? "bad" : ""} ${i === 0 ? "first" : ""}`}
            onClick={() => onStep(item.index)} aria-current={item.index === step ? "step" : undefined}>
            <span className="rails" aria-hidden>
              {lanes.map((actor, at) => <i key={actor} style={{ gridColumn: at + 1 }} className={at === lane && item.actor ? "on" : ""} />)}
            </span>
            <button className="number" aria-label={`Select step ${item.index}`}>{item.index}</button>
            <div className="what">
              <p><Prose text={item.text || (i === 0 ? "The start." : item.action)} />{item.source && item.source > 1 ? <span className="faint"> This depends on step {item.source}.</span> : null}</p>
              {bad && <p className="breaks">✕ {trace.violated.includes(" ") ? trace.violated : `This breaks ${trace.violated}.`}</p>}
              {trace.loop_to && item.index === last ? <p className="breaks">↻ From here the run goes back to step {trace.loop_to}, and repeats without end.</p> : null}
              {found.length > 0 && (
                <p className="deltas">
                  {found.slice(0, open === item.index ? found.length : 4).map((change) => (
                    <span key={change.path}><em>{change.path}</em> {change.before !== undefined && <><s>{change.before}</s> → </>}<b>{change.after}</b></span>
                  ))}
                  {found.length > 4 && open !== item.index && <button className="ref" onClick={(event) => { event.stopPropagation(); setOpen(item.index); }}>{found.length - 4} more</button>}
                </p>
              )}
              {Object.keys(item.state).length > 0 && (
                <details onClick={(event) => event.stopPropagation()}><summary>Recorded state</summary>
                  <table className="state"><tbody>{Object.entries(item.state).map(([key, value]) => <tr key={key}><th>{key}</th><td>{show(value)}</td></tr>)}</tbody></table>
                </details>
              )}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

/** Scroll the current step into view inside its own box, without a jump of the page. */
export function useFollow(step: number, run?: string) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const element = box.current?.querySelector<HTMLElement>(".beat.now");
    if (element && box.current && box.current.scrollHeight > box.current.clientHeight)
      box.current.scrollTo({ top: element.offsetTop - box.current.clientHeight / 3 });
  }, [step, run]);
  return box;
}
