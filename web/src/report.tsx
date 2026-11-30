import { useCallback, useEffect, useMemo, useState } from "react";
import { show, sourceLink, useClaim } from "./data";
import { Diff, Exhibits, SourceLines } from "./exhibits";
import { Graph } from "./graph";
import { Badge, Mark, Prose } from "./parts";
import { StateChart, chartOfGraph, chartOfTrace } from "./statechart";
import { Storyline, useFollow } from "./storyline";
import type { Cell, Check, ClaimDetail, ClaimSummary, Sentence, Severity, System } from "./types";

const METER: Record<Exclude<Severity, "">, { filled: number; label: string; tone: string }> = {
  critical: { filled: 4, label: "critical", tone: "critical" }, high: { filled: 3, label: "high", tone: "critical" },
  medium: { filled: 2, label: "medium", tone: "serious" }, low: { filled: 1, label: "low", tone: "warning" },
};

export function SeverityMark({ severity }: { severity?: Severity }) {
  if (!severity) return null;
  const { filled, label, tone } = METER[severity];
  return (
    <span className={`severity ${tone}`} title={`severity: ${label}`}>
      <span aria-hidden>{[1, 2, 3, 4].map((i) => <i key={i} className={i <= filled ? "on" : ""} />)}</span> {label}
    </span>
  );
}

/** A title names the promise. Without a headline, a problem is the promise that is not true. */
export const headlineOf = (claim: ClaimSummary) =>
  claim.headline || (claim.verdict === "refuted" ? `Not true: ${claim.title.charAt(0).toLowerCase()}${claim.title.slice(1)}` : claim.title);

const big = (value: number) => value.toLocaleString("en-US");

/** How sure we are, in four questions. */
export function proofOf(claim: ClaimSummary) {
  const done = claim.evidence.filter((item) => ["holds", "refuted"].includes(item.verdict));
  const code = done.find((item) => item.subject === "code");
  const every = done.find((item) => item.strength === "bounded" || item.strength === "proved");
  const read = claim.evidence.map((item) => item.review);
  const readers = read.length > 0 && read.every((item) => item === "faithful");
  const hosts = claim.evidence.length ? Math.min(...claim.evidence.map((item) => item.confirmations)) : 0;
  const most = (items: typeof done) => Math.max(0, ...items.map((item) => item.cases ?? 0));
  const seen = most(every ? done.filter((item) => item.strength === every.strength) : done);
  const found = {
    // One counterexample is enough. The number of cases matters only for a promise that holds.
    ok: done.length > 0, name: "a concrete counterexample",
    note: every && seen > 1 ? `found in a search of ${big(seen)} states or cases` : "found by a run",
  };
  return [
    claim.verdict === "refuted" ? found : {
      ok: Boolean(every), name: every?.strength === "proved" ? "proved for every case" : "every case within the bounds",
      note: every ? (seen > 1 ? `${big(seen)} states or cases` : "no limit on the size") : seen ? `only ${big(seen)} samples so far` : "only samples so far",
    },
    { ok: Boolean(code), name: claim.verdict === "refuted" ? "reproduced on the real code" : "checked on the real code", note: code ? "the pinned source" : "only a model so far" },
    { ok: readers, name: "read by an independent reader", note: readers ? "the check means what the sentence says" : read.includes("partial") ? "the reader found a gap" : "not read yet" },
    { ok: hosts >= 2, name: "two machines agree", note: hosts ? `${hosts} ${hosts === 1 ? "machine" : "machines"}` : "not run yet" },
  ];
}

/** Keep the first of things that look the same. */
const unique = (item: unknown, at: number, all: unknown[]) => all.findIndex((other) => JSON.stringify(other) === JSON.stringify(item)) === at;

/** Two machines agree, and a reader who did not write the check found that it means what the sentence says. */
export const confirmed = (claim: ClaimSummary) => {
  const [first, , reader, hosts] = proofOf(claim);
  return first !== undefined && reader.ok && hosts.ok;
};

export function Draft({ claim }: { claim: ClaimSummary }) {
  if (confirmed(claim)) return null;
  const [, , reader, hosts] = proofOf(claim);
  const missing = [!reader.ok && reader.note, !hosts.ok && "one machine only"].filter(Boolean).join(", ");
  return <span className="badge warning" title="This result can still change."><span className="icon" aria-hidden>◌</span>draft: {missing}</span>;
}

interface Scene { key: string; check: Check; cell: Cell; label: string }

function scenesOf(claim: ClaimDetail): Scene[] {
  const found: Scene[] = [];
  for (const role of ["main", "control"]) {
    for (const check of claim.checks) {
      for (const cell of check.cells) {
        if (cell.role !== role || !cell.outcome?.trace?.steps.length) continue;
        const label = role === "control" ? cell.title || words(cell.variant) : check.subject === "code" ? "On the real code" : "In the model";
        found.push({ key: `${check.id}/${cell.variant}`, check, cell, label });
      }
    }
  }
  // Runs with the same label need the part that differs.
  const labels = found.map((item) => item.label);
  for (const item of found) {
    const same = found.filter((other, at) => labels[at] === labels[found.indexOf(item)] && other !== item);
    if (item.cell.role === "main" && same.length > 0)
      item.label += `: ${same.some((other) => other.check === item.check) ? item.cell.variant : item.check.title.charAt(0).toLowerCase() + item.check.title.slice(1)}`;
  }
  return found;
}

const refParts = (ref: string) => {
  const kind = ref.slice(0, ref.indexOf(":")), rest = ref.slice(ref.indexOf(":") + 1);
  const [where, step] = rest.split("#");
  return { kind, where, step: Number(step) || 0 };
};

export function ReportPage({ reference, system, reload }: { reference: string; system?: System; reload: number }) {
  const { data: claim, error } = useClaim(reference, reload);
  if (error) return <p className="empty">This claim does not exist.</p>;
  if (!claim) return <p className="empty">Loading…</p>;
  return <Report key={reference} claim={claim} system={system} />;
}

function Report({ claim, system }: { claim: ClaimDetail; system?: System }) {
  const problem = claim.verdict === "refuted", told = claim.explanation;
  const scenes = useMemo(() => scenesOf(claim), [claim]);
  const story = told?.story?.length ? told.story : [];
  const named = story.flatMap((item) => item.refs).map(refParts).find((ref) => ref.kind === "step" && scenes.some((scene) => scene.key === ref.where));
  const [sceneKey, setSceneKey] = useState(named?.where ?? scenes[0]?.key ?? "");
  const [step, setStep] = useState(named?.step || 1);
  const [beat, setBeat] = useState(-1);
  const scene = scenes.find((item) => item.key === sceneKey) ?? scenes[0];
  const trace = scene?.cell.outcome?.trace;
  const box = useFollow(step);

  const go = useCallback((sentence: Sentence, index: number) => {
    setBeat(index);
    const ref = sentence.refs.map(refParts).find((item) => item.kind === "step");
    if (!ref) return;
    setSceneKey(ref.where);
    if (ref.step) setStep(ref.step);
  }, []);
  const choose = (key: string) => { setSceneKey(key); setStep(1); setBeat(-1); };

  const mains = claim.checks.flatMap((check) => check.cells.filter((cell) => cell.role === "main").map((cell) => ({ check, cell })));
  const shown = mains.filter(({ cell }) => !problem || cell.verdict === "refuted");
  // One run of each check is enough to see. The other points of a matrix are one click away.
  const seen = new Set<string>();
  const exhibits = shown.flatMap(({ check, cell }) => {
    const first = !seen.has(check.id);
    if (cell.outcome?.exhibits?.length) seen.add(check.id);
    return first ? cell.outcome?.exhibits ?? [] : [];
  }).filter(unique);
  const more = shown.filter(({ check, cell }) => cell.outcome?.exhibits?.length && shown.find((other) => other.check === check && other.cell.outcome?.exhibits?.length)?.cell !== cell);
  const pictures = exhibits.filter((item) => item.kind === "states"), things = exhibits.filter((item) => item.kind !== "states");
  const controls = claim.checks.flatMap((check) => check.cells.filter((cell) => cell.role === "control").map((cell) => ({ check, cell })));
  const examples = shown.filter(({ check, cell }) => cell.outcome?.counterexample && check.subject === "code");
  const repairs = controls.filter(({ cell }) => cell.verdict === "holds");
  const breakers = controls.filter(({ cell }) => cell.verdict === "refuted");

  return (
    <article className={`report ${problem ? "problem" : "promise"}`}>
      <p className="crumbs"><a href="#/">all results</a> / <a href={`#/s/${claim.system.slug}`}>{claim.system.title}</a></p>
      <p className="meta kicker">
        {problem ? <Badge verdict="refuted" label={claim.finding ? "problem in the real code" : "problem in the model"} />
          : claim.verdict === "holds" ? <Badge verdict="holds" label="this promise holds" /> : <Badge verdict={claim.verdict} />}
        <SeverityMark severity={claim.severity} /><Draft claim={claim} /><span>{claim.id}</span>
      </p>
      <h1>{headlineOf(claim)}</h1>
      {(told?.impact || claim.why) && <p className="lead"><Prose text={told?.impact || claim.why} /></p>}
      <div className="sure">{proofOf(claim).map((item) => (
        <div key={item.name} className={item.ok ? "yes" : "no"}><b><Mark verdict={item.ok ? "holds" : "open"} /> {item.name}</b><span>{item.note}</span></div>
      ))}</div>
      <div className="promise-line"><span>{problem ? "The promise that breaks" : "The promise"}</span><blockquote className={problem ? "broken" : ""}><Prose text={claim.statement} /></blockquote></div>

      {(story.length > 0 || trace) && (
        <section>
          <h2>{problem ? "What happens" : "What it withstands"}</h2>
          <div className={trace ? "scene" : ""}>
            {story.length > 0 && (
              <ol className="beats">{story.map((item, i) => {
                const steps = item.refs.map(refParts).filter((ref) => ref.kind === "step" && scenes.some((one) => one.key === ref.where));
                return (
                  <li key={i} className={`${i === beat ? "now" : ""} ${steps.length ? "active" : ""}`} onClick={() => go(item, i)}>
                    <p><Prose text={item.text} /></p>
                    {steps.length > 0 && <span className="faint">step {steps.map((ref) => ref.step).join(", ")}</span>}
                  </li>
                );
              })}</ol>
            )}
            {trace && scene && (
              <div className="stage">
                {scenes.length > 1 && <div className="tabs">{scenes.map((item) => (
                  <button key={item.key} className={item.key === scene.key ? "on" : ""} onClick={() => choose(item.key)}>
                    <Mark verdict={item.cell.verdict} /> {item.label}</button>
                ))}</div>}
                {scene.cell.role === "control" && <p className="faint control-note">This run is a control. {scene.cell.verdict === "refuted" ? "One rule was removed on purpose, and the run shows what then goes wrong." : "It has a change, and it must pass."}</p>}
                <Player key={scene.key} last={trace.steps.length} step={step} onStep={setStep} />
                <div className="stage-scroll" ref={box}><Storyline trace={trace} step={Math.min(step, trace.steps.length)} onStep={setStep} /></div>
              </div>
            )}
          </div>
        </section>
      )}

      <Charts claim={claim} scene={scene} problem={problem} />
      {pictures.length > 0 && <section><h2>The states of the real code</h2><Exhibits items={pictures} holds={!problem} /></section>}
      {things.length > 0 && <section><h2>{problem ? "See it" : "What the run saw"}</h2><Exhibits items={things} holds={!problem} />
        {more.length > 0 && <details><summary>the same for {more.length} more run{more.length > 1 ? "s" : ""}</summary>{more.slice(0, 12).map(({ check, cell }) => (
          <div key={check.id + cell.variant}><h3>{check.title}, {cell.variant}</h3><Exhibits items={cell.outcome!.exhibits!} holds={!problem} /></div>
        ))}</details>}</section>}
      {problem && things.length === 0 && examples.length > 0 && (
        <section><h2>See it</h2>{examples.map(({ check, cell }) => (
          <figure key={check.id + cell.variant} className="exhibit">{examples.length > 1 && <figcaption>{check.title}</figcaption>}
            <table className="state wide"><tbody>{Object.entries(cell.outcome!.counterexample!).map(([name, value]) => <tr key={name}><th>{name}</th><td>{show(value)}</td></tr>)}</tbody></table>
          </figure>
        ))}</section>
      )}

      {claim.checks.filter((check) => check.engine === "lean").map((check) => <Proof key={check.id} check={check} />)}

      {(claim.excerpts?.length ?? 0) > 0 && (
        <section><h2>Where it is in the code</h2>
          {claim.excerpts!.map((item, i) => <SourceLines key={i} item={item} source={claim.system.source} link={sourceLink(claim.system.source, item.file, item.lines)} />)}
        </section>
      )}

      {problem && (repairs.length > 0 || (told?.fix?.length ?? 0) > 0) && (
        <section className="counter"><h2>The counterproof: with a repair, it is safe</h2>
          {told?.fix?.map((item, i) => <p key={i} className="lead"><Prose text={item.text} /></p>)}
          <div className="versus">
            <div className="side bad"><h3>As it is</h3>{shown.filter((item, at) => shown.findIndex((other) => other.check === item.check && other.cell.outcome?.summary === item.cell.outcome?.summary) === at).map(({ check, cell }) => <p key={check.id + cell.variant}><Mark verdict={cell.verdict} /> <b>{check.subject === "code" ? "real code" : check.engine}</b> {cell.outcome?.summary}</p>)}</div>
            <div className="side good"><h3>With the repair</h3>{repairs.map(({ check, cell }) => <p key={check.id + cell.variant}><Mark verdict="holds" /> <b>{check.subject === "code" ? "real code" : check.engine}</b> {cell.title || words(cell.variant)}. {cell.outcome?.summary}</p>)}
              {repairs.length === 0 && <p className="faint">No run shows a repair yet.</p>}</div>
          </div>
          {repairs.map(({ cell }) => cell.changes?.patch ?? []).filter((edits) => edits.length > 0).filter(unique).map((edits, i) => <Diff key={i} edits={edits} />)}
        </section>
      )}

      {breakers.length > 0 && (
        <section><h2>{problem ? "How we know that the check sees faults" : "The counterproof: what would break it"}</h2>
          <p className="faint measure">Each control changes one rule on purpose. The check must then fail. A check that cannot fail proves nothing.</p>
          <div className="cards">{breakers.map(({ check, cell }) => (
            <div key={check.id + cell.variant} className="card">
              <h3><Mark verdict="refuted" /> {cell.title || words(cell.variant)}</h3>
              <p>{cell.outcome?.summary}</p>
              <p className="faint">{check.subject === "code" ? "on the real code" : "in the model"}{cell.changes?.constants?.length ? `, ${cell.changes.constants.map((item) => `${item.name}: ${show(item.before)} → ${show(item.after)}`).join(", ")}` : ""}</p>
              {cell.outcome?.trace && <button className="ref" onClick={() => { choose(`${check.id}/${cell.variant}`); window.scrollTo({ top: document.querySelector(".scene")?.getBoundingClientRect().top ?? 0, behavior: "smooth" }); }}>see the steps</button>}
              {cell.changes?.patch?.length ? <details><summary>the change</summary><Diff edits={cell.changes.patch} /></details> : null}
            </div>
          ))}</div>
        </section>
      )}

      <section><h2>How we know</h2>
        <div className="cards">{claim.checks.map((check) => {
          const cells = check.cells.filter((cell) => cell.role === "main");
          return (
            <div key={check.id} className="card">
              <p className="meta"><Badge verdict={check.verdict} /><span className="engine">{ENGINE[check.engine] ?? check.engine}</span></p>
              <h3>{check.title}</h3>
              {cells.slice(0, 3).map((cell) => <p key={cell.variant}>{cell.outcome?.summary ?? "Not run yet."}</p>)}
              {cells.length > 3 && <p className="faint">and {cells.length - 3} more runs</p>}
              {check.bounds && <p className="faint"><b>Bounds.</b> {check.bounds}</p>}
              {check.assumptions.length > 0 && <details><summary>{check.assumptions.length} assumption{check.assumptions.length > 1 ? "s" : ""}</summary><ul>{check.assumptions.map((item) => <li key={item}>{item}</li>)}</ul></details>}
              {check.review && !check.review_stale
                ? <details><summary>an independent reader says: {check.review.verdict}</summary><p>{check.review.notes}</p></details>
                : <p className="faint">No independent reader yet.</p>}
            </div>
          );
        })}</div>
      </section>

      {(told?.summary.length ?? 0) > 0 && <section><h2>In detail</h2>{told!.summary.map((item, i) => <p key={i} className="measure"><Prose text={item.text} /></p>)}</section>}
      {(told?.limits?.length ?? 0) > 0 && <section><h2>What this does not show</h2><ul className="measure">{told!.limits!.map((item, i) => <li key={i}><Prose text={item.text} /></li>)}</ul></section>}
      {(told?.next.length ?? 0) > 0 && <section><h2>What comes next</h2><ul className="measure">{told!.next.map((item, i) => <li key={i}><Prose text={item.text} /></li>)}</ul></section>}
      <section><h2>Run it yourself</h2>
        <pre className="code"><code>{`badstate check ${claim.ref} --force      # run every check again\nbadstate status ${claim.ref}             # verdicts, controls, readers`}</code></pre>
        <p><a href={`#/c/${claim.ref}`}>All files, runs, and statements of this claim</a>{system?.question && <span className="faint">. You asked: {system.question}</span>}</p>
      </section>
    </article>
  );
}

/** `control:orderIsNeeded` as words. */
function words(name: string): string {
  const text = name.replace(/^.*:/, "").replace(/([a-z])([A-Z])/g, "$1 $2").replace(/[-_]/g, " ").toLowerCase();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function Proof({ check }: { check: Check }) {
  const result = (id: string) => check.cells.find((cell) => cell.variant === `obligation:${id}`)?.outcome?.obligation?.proved;
  const steps = check.obligations.filter((item) => !item.control);
  if (steps.length < 2) return null;
  return (
    <section><h2>The proof, one step at a time</h2>
      <Graph nodes={steps.map((item) => ({ id: item.id, title: words(item.id), icon: result(item.id) ? "✓" : "○", tone: result(item.id) ? "good" : "warning" }))}
        edges={steps.flatMap((item) => (item.uses ?? []).map((use) => ({ from: use, to: item.id })))} />
      <p className="faint measure">Each box is one statement with its own proof. An arrow says that one proof uses another. Two kernels checked all of them.</p>
    </section>
  );
}

const ENGINE: Record<string, string> = {
  tlc: "TLA+ model, every state", lean: "Lean proof", smt: "Z3", python: "runs the real code", cargo: "runs the real code, Rust", trace: "real logs against the model",
};

function Player({ last, step, onStep }: { last: number; step: number; onStep: (step: number) => void }) {
  const [playing, setPlaying] = useState(false);
  useEffect(() => {
    if (!playing) return;
    const timer = setTimeout(() => (step < last ? onStep(step + 1) : setPlaying(false)), 1300);
    return () => clearTimeout(timer);
  }, [playing, step, last, onStep]);
  return (
    <div className="controls">
      <button onClick={() => { if (step >= last) onStep(1); setPlaying(!playing); }}>{playing ? "❚❚ pause" : "▶ play"}</button>
      <button onClick={() => onStep(Math.max(1, step - 1))} aria-label="Previous step">←</button>
      <button onClick={() => onStep(Math.min(last, step + 1))} aria-label="Next step">→</button>
      <span className="where">step {Math.min(step, last)} of {last}</span>
    </div>
  );
}

function Charts({ claim, scene, problem }: { claim: ClaimDetail; scene?: Scene; problem: boolean }) {
  const drawn = claim.checks.flatMap((check) => check.cells.filter((cell) => cell.chart).map((cell) => ({ check, cell })));
  const rank = (item: { cell: Cell }) => (item.cell.role === "main" ? 0 : 1);
  drawn.sort((a, b) => rank(a) - rank(b));
  const [key, setKey] = useState("");
  const current = drawn.find(({ check, cell }) => `${check.id}/${cell.variant}` === key) ?? drawn[0];
  if (current) {
    const chart = current.cell.chart!;
    const [nodes, edges] = chartOfGraph(chart);
    const bad = chart.nodes.some((node) => node.bad);
    return (
      <section><h2>{chart.title || "The states"}</h2>
        {drawn.length > 1 && <div className="tabs">{drawn.slice(0, 8).map(({ check, cell }) => (
          <button key={check.id + cell.variant} className={cell === current.cell ? "on" : ""} onClick={() => setKey(`${check.id}/${cell.variant}`)}>
            <Mark verdict={cell.verdict} /> {cell.role === "control" ? cell.title : drawn.filter((item) => item.cell.role === "main").length > 1 ? `${check.title} ${cell.variant}` : "as it is"}</button>
        ))}</div>}
        <StateChart nodes={nodes} edges={edges}
          caption={`All ${big(chart.states)} states of the model and ${big(chart.moves)} moves between them. Each box joins the states with the same ${chart.by.join(" and ")}.${bad ? " The red line is the shortest way to the bad state, and its numbers are the steps above." : " No path reaches a bad state."}`} />
      </section>
    );
  }
  const trace = scene?.cell.outcome?.trace;
  const path = trace && scene ? chartOfTrace(trace, scene.check) : null;
  if (!path || !problem) return null;
  return (
    <section><h2>{scene!.check.chart!.title || "The way to the bad state"}</h2>
      <StateChart nodes={path[0]} edges={path[1]} caption="Only the states of this run. The numbers are the steps above." />
    </section>
  );
}
