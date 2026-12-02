import { useEffect, useMemo, useState } from "react";
import { show, sourceLink, useClaim } from "./data";
import { ASSESSMENTS, assessmentOf, gapsOf, headlineOf, scopeOf, subjectOf } from "./evidence";
import { Diff, Exhibits, SourceLines } from "./exhibits";
import { Graph } from "./graph";
import { Badge, Prose, look } from "./parts";
import { StateChart, chartOfGraph, chartOfTrace } from "./statechart";
import { Storyline, useFollow } from "./storyline";
import type { Cell, Check, ClaimDetail, ClaimSummary, Severity, System } from "./types";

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

export function Draft({ claim }: { claim: ClaimSummary }) {
  const gaps = gapsOf(claim);
  return gaps.length ? <span className="badge warning" title={gaps.join("\n")}>Draft</span> : null;
}

export function AssessmentNote({ claim }: { claim: ClaimSummary }) {
  const kind = assessmentOf(claim), assessment = claim.assessment, gaps = gapsOf(claim);
  return (
    <aside className="assessment">
      <div className="meta">Contract assessment <b className={`assessment-tag ${kind}`}>{ASSESSMENTS[kind]}</b>
        {(kind === "bug" || kind === "conditional") && <SeverityMark severity={claim.severity} />}
      </div>
      {!assessment ? <p>No contract assessment is recorded.</p>
        : kind === assessment.kind ? <p><Prose text={assessment.reason} /></p>
        : <details><summary>{assessment.stale ? "The evidence or explanation changed. Show the earlier opinion." : "The evidence is incomplete. Show the recorded opinion."}</summary>
          <p><Prose text={assessment.reason} /></p>
        </details>}
      {assessment && <p className="faint">This opinion may be AI-written. It is separate from the statement review and cannot change the checker verdict.</p>}
      {gaps.length > 0 && <div className="evidence-gaps">
        <b>Why this result is a draft</b>
        <ul>{gaps.map((gap, i) => <li key={i}>{gap}</li>)}</ul>
      </div>}
    </aside>
  );
}

interface Scene { key: string; check: Check; cell: Cell }

const big = (value: number) => value.toLocaleString("en-US");
const runName = (cell: Cell) => `${cell.role === "control" ? "Control" : cell.role === "main" ? "Main run" : "Obligation"} · ${cell.title || cell.variant}`;

export function ReportPage({ reference, system, reload, published }: {
  reference: string; system?: System; reload: number; published: boolean;
}) {
  const { data: claim, error } = useClaim(reference, reload);
  if (error) return <p className="empty" role="alert">This claim could not load. {error}</p>;
  if (!claim) return <p className="empty">Loading…</p>;
  return <Report key={reference} claim={claim} system={system} published={published} />;
}

function Report({ claim, system, published }: { claim: ClaimDetail; system?: System; published: boolean }) {
  const told = claim.explanation;
  const scenes = useMemo(() => claim.checks.flatMap((check) => check.cells.map((cell) => (
    { key: `${check.id}/${cell.variant}`, check, cell }
  ))), [claim]);
  const first = (items: Scene[]) => {
    const mains = items.filter(({ cell }) => cell.role === "main");
    return items.find(({ cell }) => cell.verdict === "conflict")
      ?? mains.find(({ check, cell }) => check.subject === "code" && cell.verdict === "refuted")
      ?? mains.find(({ cell }) => cell.verdict === "refuted")
      ?? mains.find(({ check }) => check.subject === "code") ?? mains[0] ?? items[0];
  };
  const [sceneKey, setSceneKey] = useState("");
  const [step, setStep] = useState(1);
  const scene = scenes.find((item) => item.key === sceneKey) ?? first(scenes);
  const choose = (key: string, n = 1, scroll = false) => {
    setSceneKey(key);
    setStep(n);
    if (scroll) document.getElementById("inspect-run")?.focus();
  };
  const story = told?.story ?? [];
  const trace = scene?.cell.outcome?.trace;
  const box = useFollow(step, scene?.key);
  const revision = claim.system.source.commit;

  return (
    <article className="report">
      <p className="crumbs"><a href="#/board">all evidence</a> / <a href={`#/s/${claim.system.slug}`}>{claim.system.title}</a></p>
      <p className="meta kicker">
        <Badge verdict={claim.verdict} /><Draft claim={claim} /><span>{claim.id}</span>
        {published && <span>Published result</span>}
        {revision && <span title={revision}>Source pin <code>{revision.slice(0, 12)}</code></span>}
        <a href={`#/c/${claim.ref}`}>Files and attempts</a>
      </p>
      <h1>{headlineOf(claim)}</h1>
      <div className="promise-line">
        <span>Claim · {claim.origin}</span>
        <blockquote className={claim.verdict === "refuted" ? "broken" : ""}><Prose text={claim.statement} /></blockquote>
      </div>
      <AssessmentNote claim={claim} />

      <section>
        <h2>What the checks establish</h2>
        <p className="measure">Each verdict applies to the subject and assumptions of that check. A model proof does not extend to an implementation. A counterexample shows one way the stated claim can fail.</p>
        <div className="scope-grid">{claim.checks.map((check) => {
          const runs = scenes.filter((item) => item.check === check);
          const main = first(runs);
          const controls = runs.filter(({ cell }) => cell.role === "control");
          const review = check.review_stale ? "stale" : check.review?.verdict ?? "missing";
          const cases = claim.evidence.find((item) => item.check === check.id)?.cases;
          return (
            <div key={check.id} className="card">
              <p className="meta"><b>{subjectOf(check)}</b><span>{check.engine} · {check.id}</span>
                <Badge verdict={check.verdict} label={["refuted", "holds"].includes(check.verdict) ? scopeOf(check) : undefined} />
              </p>
              <h3>{check.title}</h3>
              {check.bounds && <p>{check.bounds}</p>}
              {!!cases && <p className="faint">{big(cases)} {check.engine === "tlc" ? "states" : "cases"} recorded across main runs.</p>}
              <p className="meta">{check.confirmations} {check.confirmations === 1 ? "host" : "hosts"} · controls {check.controls} · review {review}</p>
              {check.assumptions.length > 0 && <details><summary>Assumptions ({check.assumptions.length})</summary>
                <ul>{check.assumptions.map((item, i) => <li key={i}>{item}</li>)}</ul></details>}
              {check.review && <details><summary>Statement review by {check.review.reader}</summary><p>{check.review.notes}</p></details>}
              {controls.length > 0 && <details><summary>Compare controls ({controls.length})</summary>
                <p>A control has a known answer. Passing a control does not establish a general repair.</p>
                <ul>{controls.map(({ key, cell }) => <li key={key}>
                  <button onClick={() => choose(key, 1, true)}>{cell.title || cell.variant}</button>
                  <p>Expected {look(cell.expect).label} · observed {look(cell.verdict).label}</p>
                  {cell.required_violation && <p>Required violation · <code>{cell.required_violation}</code></p>}
                  {cell.control_error && <p>{cell.control_error}</p>}
                </li>)}</ul>
              </details>}
              {main && <button className="inspect" onClick={() => choose(main.key, 1, true)}>
                {main.cell.verdict === "refuted" ? "Inspect counterexample" : "Inspect run"} ↓
              </button>}
            </div>
          );
        })}</div>
      </section>

      {scene && <section>
        <h2 id="inspect-run" tabIndex={-1}>Inspect one run</h2>
        <div className="run-choice">
          <label htmlFor="run">Check and variant</label>
          <select id="run" value={scene.key} onChange={(event) => choose(event.target.value)}>
            {claim.checks.map((check) => <optgroup key={check.id} label={`${subjectOf(check)} · ${check.title}`}>
              {scenes.filter((item) => item.check === check).map(({ key, cell }) =>
                <option key={key} value={key}>{check.id} · {runName(cell)} · {look(cell.verdict).label}</option>)}
            </optgroup>)}
          </select>
        </div>
        <RunSummary key={`summary/${scene.key}`} scene={scene} choose={choose} />
        {scene.check.engine === "lean" && <Proof check={scene.check} />}
        {(story.length > 0 || !!trace?.steps.length) && (
          <div className={trace?.steps.length ? "scene" : ""}>
            {story.length > 0 && (
              <div>
                <h3>Scenario for the claim</h3>
                <ol className="beats">{story.map((item, i) => {
                  const refs = item.refs.flatMap((ref) => {
                    const match = /^step:(.*)#(\d+)$/.exec(ref);
                    if (!match) return [];
                    const run = scenes.find((one) => one.key === match[1]);
                    const n = Number(match[2]);
                    return run && n > 0 && n <= (run.cell.outcome?.trace?.steps.length ?? 0) ? [{ run, n }] : [];
                  });
                  return <li key={i} className={refs.some(({ run, n }) => run === scene && n === step) ? "now" : ""}>
                    <p><Prose text={item.text} /></p>
                    {refs.map(({ run, n }, j) => <button key={j} className="ref" onClick={() => choose(run.key, n)}>
                      {run.key} · step {n}
                    </button>)}
                  </li>;
                })}</ol>
              </div>
            )}
            {!!trace?.steps.length && (
              <div className="stage">
                <b>{scene.key} · {scene.cell.role}</b>
                <Player key={scene.key} last={trace.steps.length} step={step} onStep={setStep} />
                <div className="stage-scroll" ref={box}><Storyline key={scene.key} trace={trace} step={Math.min(step, trace.steps.length)} onStep={setStep} /></div>
              </div>
            )}
          </div>
        )}
        <RunData key={`data/${scene.key}`} scene={scene} />
      </section>}

      {told && <section><h2>Explanation</h2>
        {(told.impact || claim.why) && <p className="lead"><Prose text={told.impact || claim.why} /></p>}
        {told.summary.map((item, i) => <p key={i} className="measure"><Prose text={item.text} /></p>)}
        {!!told.limits?.length && <><h3>What this does not show</h3><ul className="measure">{told.limits.map((item, i) => <li key={i}><Prose text={item.text} /></li>)}</ul></>}
        {!!told.fix?.length && <><h3>Possible changes</h3>{told.fix.map((item, i) => <p key={i} className="measure"><Prose text={item.text} />
          {item.refs.filter((ref) => ref.startsWith("cell:") && scenes.some((one) => one.key === ref.slice(5))).map((ref) =>
            <button key={ref} className="ref" onClick={() => choose(ref.slice(5), 1, true)}>{ref.slice(5)}</button>)}
        </p>)}</>}
        {!!told.next.length && <><h3>Open questions</h3><ul className="measure">{told.next.map((item, i) => <li key={i}><Prose text={item.text} /></li>)}</ul></>}
      </section>}

      {!!claim.excerpts?.length && <details><summary>Excerpts from the pinned source</summary>
        {claim.excerpts.map((item, i) => <SourceLines key={i} item={item} source={claim.system.source} link={sourceLink(claim.system.source, item.file, item.lines)} />)}
      </details>}
      <section><h2>Run it yourself</h2>
        <p>Review the source and harness before running them. To repeat every check on two hosts, configure both with the required tools.</p>
        {claim.system.source.type === "folder" && <p>Folder sources use local hosts by default. Only add <code>--hosts</code> if you trust each named host with the source. For a single local replay, use <code>--confirm 1</code>.</p>}
        {published ? <p>Use a trusted copy of the results repository. Verify its records first. The trial leaves those records unchanged. See <code>rerun/</code> for standalone scripts.</p>
          : <p>The first command verifies saved worker output locally. The second runs the checks again and records new attempts. To leave the ledger unchanged, add <code>--try</code>.</p>}
        {/^[\w.-]+\/[\w.-]+$/.test(claim.ref) && !claim.ref.startsWith("-") && <pre className="code"><code>{published
          ? `badstate verify .\nbadstate check ${claim.ref} --force --confirm 2 --try`
          : `badstate recheck ${claim.ref}\nbadstate check ${claim.ref} --force --confirm 2\nbadstate status ${claim.ref} --strict`}</code></pre>}
        <p><a href={`#/c/${claim.ref}`}>Inspect files, attempts and statement reviews</a></p>
        {system?.question && <p className="faint">Your question · {system.question}</p>}
      </section>
    </article>
  );
}

function RunSummary({ scene, choose }: { scene: Scene; choose: (key: string) => void }) {
  const { check, cell } = scene, changes = cell.changes;
  const control = cell.role === "control";
  const mains = check.cells.filter((item) => item.role === "main");
  const compare = control && mains.length === 1 ? mains[0] : null;
  return <div className="run-summary">
    {compare && <div className="baseline">
      <p className="meta"><Badge verdict={compare.verdict} /><b>{subjectOf(check)}</b>
        <button onClick={() => choose(`${check.id}/${compare.variant}`)}>Inspect main run</button>
      </p>
      <p className="measure">{compare.refusal || compare.outcome?.summary || "No current result."}</p>
    </div>}
    <p className="meta"><Badge verdict={cell.verdict} /><b>{subjectOf(check)}</b><span>{runName(cell)}</span>
      {control && <span>Expected {look(cell.expect).label}</span>}
      {cell.required_violation && <span>Required violation · <code>{cell.required_violation}</code></span>}
      {cell.control_error && <span>{cell.control_error}</span>}
    </p>
    <p className="measure">{cell.refusal || cell.outcome?.summary || "No current result."}</p>
    {cell.verdict === "conflict" && <p>Runs disagree. The selected outcome illustrates only one of them.</p>}
    {!!cell.disagreements?.length && <ul className="measure">{cell.disagreements.map((row, i) => <li key={i}>
      <Badge verdict={row.verdict} /> <b>{row.checker} · {row.host}</b> {row.summary}
    </li>)}</ul>}
    {control && <p className="faint">This control tests a known answer. Changes below are relative to the main settings of the check.</p>}
    {Object.keys(cell.point).length > 0 && <p>Matrix point · <code>{show(cell.point)}</code></p>}
    {changes?.commit && <p>Source revision override · <code>{changes.commit}</code></p>}
    {control && !!changes?.settings?.length && <p>Other changed settings · <code>{changes.settings.join(", ")}</code></p>}
    {!!changes?.constants?.length && <ul>{changes.constants.map((item) =>
      <li key={item.name}><code>{item.name} · {control && `${show(item.before)} → `}{show(item.after)}</code></li>)}</ul>}
    {!!changes?.patch?.length && <details><summary>Edits applied in this run ({changes.patch.length})</summary><Diff edits={changes.patch} /></details>}
    {!!changes?.undone?.length && <details><summary>Edits omitted in this run ({changes.undone.length})</summary><Diff edits={changes.undone} /></details>}
    {cell.job_id && <details><summary>Run identity</summary><p>Job · <code>{cell.job_id}</code></p><p>Statement · <code>{check.statement_digest}</code></p></details>}
  </div>;
}

function RunData({ scene }: { scene: Scene }) {
  const { check, cell } = scene, { chart, outcome } = cell;
  const graph = chart ? chartOfGraph(chart) : outcome?.trace && chartOfTrace(outcome.trace, check);
  return <>
    {graph && <>
      <h3>{chart?.title || "States in this run"}</h3>
      <StateChart nodes={graph[0]} edges={graph[1]}
        caption={chart ? `Illustration of ${big(chart.states)} model states and ${big(chart.moves)} moves. Each box groups states with the same ${chart.by.join(" and ")}.`
          : "Only the states in the selected trace appear here."} />
    </>}
    {outcome?.exhibits && <div className={cell.verdict === "holds" ? "promise" : ""}>
      <Exhibits items={outcome.exhibits} holds={cell.verdict === "holds"} />
    </div>}
    {outcome?.counterexample && <details open={!outcome.exhibits?.length}>
      <summary>Recorded counterexample · {scene.key}</summary>
      <div className="scroll"><table className="state wide"><tbody>{Object.entries(outcome.counterexample).map(([name, value]) =>
        <tr key={name}><th>{name}</th><td>{show(value)}</td></tr>)}</tbody></table></div>
    </details>}
  </>;
}

function Proof({ check }: { check: Check }) {
  const result = (id: string) => check.cells.some((cell) => cell.variant === `obligation:${id}` && cell.verdict === "holds" && cell.outcome?.obligation?.proved);
  const steps = check.obligations.filter((item) => !item.control);
  if (steps.length < 2) return null;
  return (
    <section><h3>Lean obligations for {check.id}</h3>
      <Graph nodes={steps.map((item) => ({ id: item.id, title: item.id, icon: result(item.id) ? "✓" : "○", tone: result(item.id) ? "good" : "warning" }))}
        edges={steps.flatMap((item) => (item.uses ?? []).map((use) => ({ from: use, to: item.id })))} />
      <p className="faint measure">Each arrow points to a statement that uses an earlier one. A check mark means the individual obligation passed. The assembly checks how the statements fit together.</p>
    </section>
  );
}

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
