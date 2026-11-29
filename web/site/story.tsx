import { useEffect, useRef, useState, type ReactNode } from "react";
import { createSpace, facts, type Report, type View } from "./space";
import type { Trace } from "../src/types";

/** The views that the page moves through. The number is the scene, counted in heights of the screen. */
const FULL = facts.depth + 6;
const WIDE: [number, View][] = [
  [0, { pitch: -24, yaw: -15, zoom: 0.95, x: 0.39, y: 0.06, dark: 0.44, tests: 0.5, wave: -1, bad: 1, run: 0, follow: 0 }],
  [0.35, { pitch: -24, yaw: -15, zoom: 0.95, x: 0.39, y: 0.06, dark: 0.44, tests: 0.5, wave: -1, bad: 1, run: 0, follow: 0 }],
  [1, { pitch: -34, yaw: 8, zoom: 1.08, x: 0.36, y: 0, dark: 0.08, tests: 1, wave: -1, bad: 0, run: 0, follow: 0 }],
  [1.5, { pitch: -40, yaw: 14, zoom: 1.08, x: 0.36, y: 0, dark: 0.08, tests: 1, wave: -1, bad: 0, run: 0, follow: 0 }],
  [2.3, { pitch: -18, yaw: -10, zoom: 1.02, x: 0.36, y: 0.03, dark: 0.06, tests: 0, wave: facts.depth + 1, bad: 0, run: 0, follow: 0 }],
  [2.6, { pitch: -16, yaw: -12, zoom: 1.02, x: 0.36, y: 0.03, dark: 0.06, tests: 0, wave: facts.depth + 4, bad: 0, run: 0, follow: 0 }],
  [3, { pitch: -20, yaw: -8, zoom: 1.02, x: 0.38, y: 0.14, dark: -0.5, tests: 0, wave: FULL, bad: 1, run: 0, follow: 0 }],
  [3.5, { pitch: -24, yaw: 6, zoom: 1.14, x: 0.38, y: 0.2, dark: -0.5, tests: 0, wave: FULL, bad: 1, run: 0, follow: 0.15 }],
  [4, { pitch: -30, yaw: 14, zoom: 1.9, x: 0.4, y: 0.18, dark: -0.55, tests: 0, wave: FULL, bad: 1, run: 0.05, follow: 0.85 }],
  [5.4, { pitch: -30, yaw: 18, zoom: 1.9, x: 0.4, y: -0.1, dark: -0.55, tests: 0, wave: FULL, bad: 1, run: facts.run, follow: 0.85 }],
  [6.1, { pitch: -22, yaw: -12, zoom: 0.95, x: 0.39, y: 0.06, dark: -0.2, tests: 0, wave: FULL, bad: 1, run: facts.run, follow: 0 }],
];
const RUN_FROM = 4, RUN_TO = 5.4;
const KEYS = Object.keys(WIDE[0][1]) as (keyof View)[];

function viewAt(scene: number, narrow: boolean): View {
  let i = 0;
  while (i < WIDE.length - 2 && WIDE[i + 1][0] <= scene) i++;
  const [a, from] = WIDE[i], [b, to] = WIDE[i + 1];
  const t = Math.max(0, Math.min(1, (scene - a) / (b - a))), ease = t * t * (3 - 2 * t);
  const view = {} as View;
  for (const key of KEYS) view[key] = from[key] + (to[key] - from[key]) * (key === "run" || key === "wave" ? t : ease);
  if (narrow) { view.x = 0; view.y = 0.46 + view.y * 0.3; view.zoom = Math.min(view.zoom * 1.1, 1.3); }
  return view;
}

const count = (value: number) => value.toLocaleString("en-US");

function Panel({ report, scene }: { report: Report | null; scene: number }) {
  let text: ReactNode = `${count(facts.states)} states and ${count(facts.steps)} steps of one job queue, as TLC found them`;
  if (report && scene > 0.6 && scene < 1.75) {
    text = <><b>{count(report.tests)}</b> runs without a fault, in your browser. They saw <b>{count(report.seen)}</b> of {count(facts.states)} states. <b>0</b> failed.</>;
  } else if (report && scene >= 1.75 && scene < 2.75) {
    text = <>The search visited <b>{count(report.visited)}</b> of {count(facts.states)} states.</>;
  } else if (scene >= 2.75) {
    text = <><b>{count(facts.states)}</b> states, all visited. <b className="red">{facts.bad}</b> break the rule.</>;
  }
  return <p className="hud">{text}</p>;
}

export function Story({ trace, claim, hero }: { trace: Trace; claim: string; hero: ReactNode }) {
  const canvas = useRef<HTMLCanvasElement>(null), root = useRef<HTMLDivElement>(null);
  const [report, setReport] = useState<Report | null>(null);
  const [scene, setScene] = useState(0);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    const narrow = window.matchMedia("(max-width: 820px), (max-aspect-ratio: 11/10)");
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const space = canvas.current && createSpace(canvas.current, still);
    if (!space) return;
    setReady(true);
    let frame = 0, last = performance.now(), told = 0, current: View | null = null;
    const loop = (now: number) => {
      frame = requestAnimationFrame(loop);
      const box = root.current!.getBoundingClientRect();
      if (box.bottom < 0) { last = now; return; }
      const at = -box.top / window.innerHeight, wanted = viewAt(at, narrow.matches);
      const seconds = (now - last) / 1000, pull = still || !current ? 1 : 1 - Math.exp(-seconds * 6);
      last = now;
      const view = {} as View;
      for (const key of KEYS) view[key] = current ? current[key] + (wanted[key] - current[key]) * pull : wanted[key];
      current = view;
      const found = space.draw(view, now / 1000, seconds);
      if (now - told > 110) { told = now; setReport(found); setScene(at); }
    };
    frame = requestAnimationFrame(loop);
    return () => { cancelAnimationFrame(frame); space.dispose(); };
  }, []);

  const steps = trace.steps.slice(1);
  const done = Math.max(0, Math.min(steps.length, Math.ceil(((scene - RUN_FROM) / (RUN_TO - RUN_FROM)) * steps.length)));
  return (
    <div className={`story ${ready ? "live" : ""}`} ref={root}>
      <div className="stage" aria-hidden><canvas ref={canvas} /><Panel report={report} scene={scene} /></div>
      <div className="scenes">
        <section className="scene hero">{hero}</section>
        <section className="scene">
          <h2>Your tests live here.</h2>
          <p>This is the job queue that badstate runs on: one job and two machines. Each point is a state, and each line is a step. Distances follow the number of steps, and nobody chose the shape.</p>
          <p>As long as nothing fails, every run stays in the bright part. That is {facts.free} of {count(facts.states)} states.</p>
        </section>
        <section className="scene">
          <h2>badstate goes everywhere&nbsp;else.</h2>
          <p>A controller can stop. A machine can fall silent, and come back with an old result. The model checker takes each such step from each state, until no new state appears.</p>
        </section>
        <section className="scene">
          <h2>{facts.bad} states break a&nbsp;rule.</h2>
          <p>Our rule was simple: two results of one job come from two machines. It is false. The states that break it sit at the two far ends, where no run without a fault can go.</p>
        </section>
        <section className="scene run">
          <div>
            <h2>The way there has twelve&nbsp;steps.</h2>
            <ol>{steps.map((step, i) => (
              <li key={step.index} className={i + 1 === done ? "now" : i + 1 < done ? "done" : ""}>{step.text}</li>
            ))}</ol>
          </div>
        </section>
        <section className="scene last">
          <h2>You get the run, and not a&nbsp;warning.</h2>
          <p>The code is safe for another reason: it counts machines, and not results. The claim stays in the ledger as refuted, for the next person who changes that line.</p>
          <p className="cta"><a className="button" href={claim}>Open this claim</a></p>
        </section>
      </div>
    </div>
  );
}
