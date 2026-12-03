import { useCallback, useMemo, useState } from "react";
import { CopyMarkdown } from "./copy";
import { seconds, show, sourceLink, steer, useClaim, when } from "./data";
import { firstScene, scenesOf, scopeOf, subjectOf } from "./evidence";
import { Graph } from "./graph";
import { claimMarkdown, type ClaimContext } from "./markdown";
import { Badge, Files, Mark, Prose, look } from "./parts";
import { AssessmentNote, Draft } from "./report";
import { TracePlayer } from "./trace";
import type { Cell, Check, ClaimDetail, Note, Sentence } from "./types";

export function ClaimPage({ reference, notes, live, refresh, reload, context }: {
  reference: string; notes: Note[]; live: boolean; refresh: () => void; reload: number; context: ClaimContext;
}) {
  const { data: claim, error } = useClaim(reference, reload);
  const [steps, setSteps] = useState<Record<string, number>>({});
  const [cells, setCells] = useState<Record<string, string>>({});
  const scenes = useMemo(() => scenesOf(claim?.checks ?? []), [claim]);
  const [selected, setSelected] = useState("");
  const scene = scenes.find((item) => item.key === selected) ?? firstScene(scenes);
  const jump = useCallback((ref: string) => {
    const [kind, rest = ""] = [ref.slice(0, ref.indexOf(":")), ref.slice(ref.indexOf(":") + 1)];
    if (kind === "step" || kind === "cell" || kind === "obligation") {
      const [where, number] = rest.split("#");
      const check = where.split("/")[0];
      const variant = (kind === "obligation" ? "obligation:" : "") + where.slice(check.length + 1);
      setSelected(`${check}/${variant}`);
      setCells((all) => ({ ...all, [check]: variant }));
      if (number) setSteps((all) => ({ ...all, [`${check}/${variant}`]: Number(number) }));
      document.getElementById(`check-${check}`)?.scrollIntoView({ behavior: "smooth" });
    } else if (kind === "check") {
      document.getElementById(`check-${rest.split("/")[0]}`)?.scrollIntoView({ behavior: "smooth" });
    } else if (kind === "claim") {
      window.location.hash = `#/c/${rest.includes("/") ? rest : `${reference.split("/")[0]}/${rest}`}`;
    }
  }, [reference]);

  if (error) return <p className="empty" role="alert">This claim could not load. {error}</p>;
  if (!claim) return <p className="empty">Loading…</p>;
  return (
    <article>
      <p className="crumbs"><a href="#/">systems</a> / <a href={`#/s/${claim.system.slug}`}>{claim.system.title}</a></p>
      <h1>{claim.title}</h1>
      <div className="meta">
        <Badge verdict={claim.verdict} />
        <Draft claim={claim} />
        <span>{claim.id}</span><span>{claim.kind}</span><span>Origin · {claim.origin}</span><a href={`#/r/${claim.ref}`}>Explore the evidence</a>
        <CopyMarkdown key={scene?.key} getMarkdown={() => claimMarkdown(claim, scene, context, scene && steps[scene.key])} />
      </div>
      <blockquote><Prose text={claim.statement} /></blockquote>
      <AssessmentNote claim={claim} />
      <p className="why"><Prose text={claim.why} /></p>
      {claim.anchors.length > 0 && (
        <p className="anchors">In the code: {claim.anchors.map((anchor, i) => {
          const link = sourceLink(claim.system.source, anchor.file, anchor.lines);
          const text = `${anchor.file}:${anchor.lines}`;
          return <span key={i}>{i > 0 && ", "}{link ? <a href={link} target="_blank" rel="noreferrer">{text}</a> : <code>{text}</code>}</span>;
        })}</p>
      )}
      {claim.depends_on.length > 0 && (
        <p className="anchors">Rests on: {claim.depends_on.map((id, i) => (
          <span key={id}>{i > 0 && ", "}<a href={`#/c/${claim.system.slug}/${id}`}>{id}</a></span>
        ))}</p>
      )}
      <Explained claim={claim} jump={jump} />
      {claim.checks.map((check) => (
        <CheckSection key={check.id} check={check} chosen={cells[check.id]}
          onChoose={(variant) => {
            setSelected(`${check.id}/${variant}`);
            setCells((all) => ({ ...all, [check.id]: variant }));
          }}
          steps={steps} onStep={(key, step) => {
            setSelected(key);
            setSteps((all) => ({ ...all, [key]: step }));
          }} />
      ))}
      {live && <Steering reference={reference} notes={notes.filter((note) => note.ref === reference)} live={live} refresh={refresh} />}
    </article>
  );
}

function Refs({ sentence, jump, many }: { sentence: Sentence; jump: (ref: string) => void; many: boolean }) {
  return <>{sentence.refs.filter((ref) => !ref.startsWith("source:")).map((ref) => (
    <button key={ref} className="ref" onClick={() => jump(ref)} title={ref}>{label(ref, many)}</button>
  ))}</>;
}

function label(ref: string, many: boolean): string {
  const [kind, rest] = [ref.slice(0, ref.indexOf(":")), ref.slice(ref.indexOf(":") + 1)];
  if (kind === "step") return `${many ? `${rest.split("/")[0]} ` : ""}step ${rest.split("#")[1]}`;
  if (kind === "obligation") return rest.split("/")[1];
  if (kind === "cell") return rest.split("/").slice(1).join("/").replace("control:", "");
  return rest;
}

function Explained({ claim, jump }: { claim: ClaimDetail; jump: (ref: string) => void }) {
  if (!claim.explanation) return null;
  return (
    <section className="explained">
      <h2>In plain words</h2>
      {claim.explanation.summary.map((sentence, i) => (
        <p key={i}><Prose text={sentence.text} /> <Refs sentence={sentence} jump={jump} many={claim.checks.length > 1} /></p>
      ))}
      {claim.explanation.next.length > 0 && (
        <>
          <h3>Where this can go</h3>
          <ul>{claim.explanation.next.map((sentence, i) => (
            <li key={i}><Prose text={sentence.text} /> <Refs sentence={sentence} jump={jump} many={claim.checks.length > 1} /></li>
          ))}</ul>
        </>
      )}
      <p className="faint">Written by {claim.explanation.author}. Each link points at the evidence. No explanation changes a verdict.</p>
    </section>
  );
}

function CheckSection({ check, chosen, onChoose, steps, onStep }: {
  check: Check; chosen?: string; onChoose: (variant: string) => void;
  steps: Record<string, number>; onStep: (key: string, step: number) => void;
}) {
  const [file, setFile] = useState("");
  const isLean = check.engine === "lean";
  const cell = check.cells.find((item) => item.variant === chosen) ?? firstScene(scenesOf([check]))?.cell;
  const trace = cell?.outcome?.trace;
  const key = `${check.id}/${cell?.variant}`;
  const many = check.cells.length > 14;
  const move = useCallback((step: number) => onStep(key, step), [key, onStep]);
  return (
    <section className="check" id={`check-${check.id}`}>
      <h2><span className="engine">{check.engine}</span> {check.title}</h2>
      <p className="meta">
        <Badge verdict={check.verdict} />
        <span>{subjectOf(check)} · {scopeOf(check)}</span>
        <span>{check.confirmations} host{check.confirmations === 1 ? "" : "s"}</span>
        <span>controls: {check.controls}</span>
        {!check.expected && ["holds", "refuted"].includes(check.verdict) && <Badge verdict="vacuous" label={`expected ${check.expect}`} />}
      </p>
      {check.bounds && <p className="bounds"><b>Bounds.</b> {check.bounds}</p>}
      {check.assumptions.length > 0 && (
        <p className="bounds"><b>Assumes.</b> {check.assumptions.join(" ")}</p>
      )}
      <ReviewLine check={check} />
      {isLean && <ProofTree check={check} variant={cell?.variant} onChoose={onChoose} onFile={setFile} file={file} />}
      {!isLean && !many && <CellTable cells={check.cells} chosen={cell?.variant} onChoose={onChoose} />}
      {many && <details><summary>Select a run ({check.cells.length} variants)</summary>
        <CellTable cells={check.cells} chosen={cell?.variant} onChoose={onChoose} /></details>}
      {trace && (
        <>
          <h3>{cell.role === "control" ? `Control · ${cell.title || cell.variant}` : `Recorded trace · ${cell.variant}`}</h3>
          {many && <p className="faint">This trace: {cell.variant}</p>}
          <TracePlayer trace={trace} step={Math.min(steps[key] ?? 1, trace.steps.length)} onStep={move} />
        </>
      )}
      {!trace && cell?.outcome?.counterexample && (
        <>
          <h3>{cell.role === "control" ? `Control: ${cell.title}` : "Counterexample"}</h3>
          <table className="state"><tbody>{Object.entries(cell.outcome.counterexample).map(([name, value]) => (
            <tr key={name}><th>{name}</th><td>{show(value)}</td></tr>
          ))}</tbody></table>
        </>
      )}
      {cell?.outcome?.detail && <pre className="code">{cell.outcome.detail}</pre>}
      <details>
        <summary>Files and attempts</summary>
        <p className="faint">§ marks the files that say what is checked. Statement digest {check.statement_digest.slice(0, 12)}.</p>
        <Files files={check.files} open={file} onOpen={setFile} />
        <AttemptTable cells={check.cells} />
      </details>
    </section>
  );
}

function ReviewLine({ check }: { check: Check }) {
  if (!check.review) return <p className="review none">No independent reader has compared the formal statement with the sentence above.</p>;
  if (check.review_stale) return <p className="review stale">The statement changed after its review by {check.review.reader}.</p>;
  return (
    <p className="review"><b>Reader {check.review.reader}: {check.review.verdict}.</b> {check.review.notes}</p>
  );
}

function CellTable({ cells, chosen, onChoose }: { cells: Cell[]; chosen?: string; onChoose: (variant: string) => void }) {
  return (
    <table className="cells">
      <thead><tr><th>run</th><th>result</th><th>what happened</th><th>hosts</th></tr></thead>
      <tbody>{cells.map((cell) => (
        <tr key={cell.variant} className={cell.variant === chosen ? "on" : ""} onClick={() => onChoose(cell.variant)}>
          <td><button aria-pressed={cell.variant === chosen}>{cell.role === "control" ? <>Control · {cell.title || cell.variant}</> : cell.variant}</button></td>
          <td><Mark verdict={cell.verdict} /> {look(cell.verdict).label}</td>
          <td>{cell.refusal || cell.outcome?.summary || "not run"}</td>
          <td>{cell.hosts.join(", ")}</td>
        </tr>
      ))}</tbody>
    </table>
  );
}

function ProofTree({ check, variant, onChoose, file, onFile }: {
  check: Check; variant?: string; onChoose: (variant: string) => void; file: string; onFile: (path: string) => void;
}) {
  const result = (id: string) => check.cells.find((cell) => cell.variant === `obligation:${id}`);
  const main = check.obligations.filter((item) => !item.control);
  const controls = check.obligations.filter((item) => item.control);
  const tone = (id: string) => (result(id)?.verdict === "holds" && result(id)?.outcome?.obligation?.proved ? "good" : "warning");
  const assembly = check.cells.find((cell) => cell.variant === "assembly");
  const axioms = (assembly?.outcome?.stats.axioms as string[] | undefined) ?? [];
  const open = check.files.find((item) => item.path === file);
  const choose = (id: string) => {
    onChoose(`obligation:${id}`);
    onFile(check.obligations.find((item) => item.id === id)!.file);
  };
  return (
    <>
      <Graph selected={check.obligations.find((item) => `obligation:${item.id}` === variant)?.id}
        onSelect={choose}
        nodes={main.map((item) => ({
          id: item.id, title: item.id, tone: tone(item.id), icon: tone(item.id) === "good" ? "✓" : "○",
          note: result(item.id)?.hosts.length ? `checked on ${result(item.id)!.hosts.join(", ")}` : "open",
        }))}
        edges={main.flatMap((item) => (item.uses ?? []).map((use) => ({ from: use, to: item.id })))} />
      <p className="faint">
        Each box is one statement with its own proof file, checked alone on any host. Select a box to read its proof.
        {assembly?.outcome && <> {assembly.outcome.summary} Axioms: {axioms.join(", ") || "none"}.</>}
      </p>
      {controls.length > 0 && (
        <p className="bounds"><b>Controls.</b> {controls.map((item) => (
          <button key={item.id} className="ref" aria-pressed={variant === `obligation:${item.id}`} onClick={() => choose(item.id)}>
            <Mark verdict={result(item.id)?.verdict ?? "not-run"} /> {item.id}
          </button>
        ))} <span className="faint">Each control should refute a deliberately false statement.</span></p>
      )}
      {open && <Files files={check.files} open={file} onOpen={onFile} />}
    </>
  );
}

function AttemptTable({ cells }: { cells: Cell[] }) {
  const rows = cells.flatMap((cell) => cell.attempts.map((attempt) => ({ cell, attempt })));
  return (
    <div className="scroll">
      <table className="cells">
        <thead><tr><th>run</th><th>host</th><th>platform</th><th>sandbox</th><th>time</th><th>result</th><th>when</th></tr></thead>
        <tbody>{rows.slice(0, 60).map(({ cell, attempt }) => (
          <tr key={attempt.attempt_id}>
            <td>{cell.variant}</td><td>{attempt.host}</td><td>{attempt.platform}</td><td>{attempt.sandbox}</td>
            <td className="num">{seconds(attempt.wall_ms)}</td><td><Mark verdict={attempt.verdict} /></td><td>{attempt.sandbox ? when(attempt.started) : new Date(attempt.started * 1000).toISOString().slice(0, 10)}</td>
          </tr>
        ))}</tbody>
      </table>
      {rows.length > 60 && <p className="faint">60 of {rows.length} attempts.</p>}
    </div>
  );
}

function Steering({ reference, notes, live, refresh }: { reference: string; notes: Note[]; live: boolean; refresh: () => void }) {
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const send = (action: string) =>
    steer(reference, action, text).then(() => { setText(""); setError(""); refresh(); }, (reason) => setError(String(reason)));
  return (
    <section className="steering">
      <h2>Steer</h2>
      {notes.map((note, i) => (
        <p key={i} className="note"><b>{note.action}</b> {note.text} <span className="faint">{when(note.at)}</span></p>
      ))}
      {live ? (
        <>
          <textarea value={text} onChange={(event) => setText(event.target.value)} rows={2}
            placeholder="A question or an instruction for the agents. `badstate next` shows it." />
          <p className="controls">
            <button disabled={!text.trim()} onClick={() => send("question")}>ask</button>
            <button disabled={!text.trim()} onClick={() => send("note")}>note</button>
            <button onClick={() => send("prioritize")}>work on this first</button>
            <button onClick={() => send("park")}>park</button>
            <button onClick={() => send("clear")}>clear priority</button>
          </p>
          {error && <p className="error">{error}</p>}
        </>
      ) : <p className="faint">This is a static copy. Run <code>badstate serve</code> to steer.</p>}
    </section>
  );
}
