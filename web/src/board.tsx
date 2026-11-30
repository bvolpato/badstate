import { useState } from "react";
import { Mark, Prose, look } from "./parts";
import { Draft, SeverityMark, confirmed, headlineOf, proofOf } from "./report";
import type { ClaimSummary, Index, Shape, System } from "./types";

const WEIGHT: Record<string, number> = { critical: 4, high: 3, medium: 2, low: 1, "": 0 };
const isProblem = (claim: ClaimSummary) => claim.verdict === "refuted" && !claim.dead;
const isPromise = (claim: ClaimSummary) => claim.verdict === "holds";
const link = (claim: ClaimSummary) => `#/r/${claim.ref}`;

/** Everything in one view: what is wrong, what holds, and what nobody knows yet. */
export function Board({ index }: { index: Index }) {
  const [only, setOnly] = useState("");
  const systems = index.systems.filter((item) => item.claims.length > 0);
  const chosen = systems.filter((item) => !only || item.slug === only);
  const claims = chosen.flatMap((system) => system.claims.map((claim) => ({ claim, system })));
  const problems = claims.filter(({ claim }) => isProblem(claim))
    .sort((a, b) => Number(confirmed(b.claim)) - Number(confirmed(a.claim)) || WEIGHT[b.claim.severity ?? ""] - WEIGHT[a.claim.severity ?? ""] || Number(b.claim.finding) - Number(a.claim.finding));
  const promises = claims.filter(({ claim }) => isPromise(claim)).sort((a, b) => Number(confirmed(b.claim)) - Number(confirmed(a.claim)));
  const sure = [problems, promises].map((items) => items.filter(({ claim }) => confirmed(claim)).length);
  const drafts = problems.length + promises.length - sure[0] - sure[1];
  const open = claims.filter(({ claim }) => !isProblem(claim) && !isPromise(claim) && !claim.dead);
  const real = problems.filter(({ claim }) => claim.finding).length;
  const checked = claims.reduce((sum, { claim }) => sum + claim.evidence.reduce((part, item) => part + (item.cases ?? 0), 0), 0);
  return (
    <article className="board">
      <h1>{problems.length > 0 ? "What can go wrong" : "What holds"}</h1>
      <p className="lead">
        {count(problems.length, "promise")} {problems.length === 1 ? "breaks" : "break"}{real > 0 && <>, {real === problems.length ? (real === 1 ? "on the real code" : "all on the real code") : `${real} of them on the real code`}</>}. {count(promises.length, "promise")} {promises.length === 1 ? "holds" : "hold"} within the stated bounds.
        {drafts > 0 && <> {drafts} of these results {drafts === 1 ? "is a draft" : "are drafts"}: an independent reader or a second machine is missing.</>}
        {checked > 0 && <> The checkers looked at {checked.toLocaleString("en-US")} states and cases.</>}
      </p>
      <div className="systems">{systems.map((system) => (
        <div key={system.slug} className={`system ${only === system.slug ? "on" : ""}`}>
          <button className="pick" onClick={() => setOnly(only === system.slug ? "" : system.slug)} aria-pressed={only === system.slug}>{system.title}</button>
          <p className="faint">{system.source.repo.replace(/^https:\/\/(github\.com\/)?/, "")}{system.source.commit && ` at ${system.source.commit.slice(0, 8)}`}</p>
          <p className="marks">{[...system.claims].filter((claim) => !claim.dead).sort((a, b) => order(a) - order(b)).map((claim) => (
            <a key={claim.ref} href={link(claim)} className={look(claim.verdict).tone} title={`${claim.id}: ${headlineOf(claim)}`} aria-label={`${claim.id}, ${look(claim.verdict).label}: ${headlineOf(claim)}`}>{look(claim.verdict).icon}</a>
          ))}</p>
          <p className="faint">{tally(system)}</p>
        </div>
      ))}</div>
      {only && <p><button onClick={() => setOnly("")}>show all systems</button></p>}

      {problems.length > 0 && <section><h2>Problems</h2>
        {problems.map(({ claim, system }) => (
          <a key={claim.ref} className="row" href={link(claim)}>
            <span className="row-shape">{claim.shape ? <Lanes shape={claim.shape} /> : <span className="row-icon">✕</span>}</span>
            <span className="row-text">
              <span className="row-title">{headlineOf(claim)}</span>
              {claim.impact && <span className="row-impact"><Prose text={claim.impact} /></span>}
              <span className="meta"><SeverityMark severity={claim.severity} /><Draft claim={claim} /><span>{system.title}</span><span>{claim.finding ? "on the real code" : "in a model"}</span><Ticks claim={claim} /></span>
            </span>
          </a>
        ))}</section>}

      {promises.length > 0 && <section><h2>Promises that hold</h2>
        <div className="cards">{promises.map(({ claim, system }) => (
          <a key={claim.ref} className="card link" href={link(claim)}>
            <h3><Mark verdict="holds" /> {headlineOf(claim)}</h3>
            <p className="meta"><span>{system.title}</span><span>{strength(claim)}</span><Draft claim={claim} /><Ticks claim={claim} /></p>
          </a>
        ))}</div></section>}

      {open.length > 0 && <section><h2>Not decided yet</h2>
        <div className="cards">{open.map(({ claim, system }) => (
          <a key={claim.ref} className="card link" href={link(claim)}>
            <h3><Mark verdict={claim.verdict} /> {headlineOf(claim)}</h3>
            <p className="meta"><span>{system.title}</span><span>{look(claim.verdict).label}</span></p>
          </a>
        ))}</div></section>}
    </article>
  );
}

const count = (value: number, word: string) => `${value === 0 ? "No" : value} ${word}${value === 1 ? "" : "s"}`;
const order = (claim: ClaimSummary) => (isProblem(claim) ? 0 : isPromise(claim) ? 1 : 2);

function tally(system: System): string {
  const live = system.claims.filter((claim) => !claim.dead);
  const bad = live.filter(isProblem).length, good = live.filter(isPromise).length, rest = live.length - bad - good;
  return [bad && `${bad} broken`, good && `${good} hold`, rest && `${rest} open`].filter(Boolean).join(", ");
}

function strength(claim: ClaimSummary): string {
  const all = claim.evidence.map((item) => item.strength);
  const cases = Math.max(0, ...claim.evidence.map((item) => item.cases ?? 0));
  const word = all.includes("proved") ? "proved" : all.includes("bounded") ? "every case in the bounds" : "sampled";
  return cases ? `${word}, ${cases.toLocaleString("en-US")} cases` : word;
}

function Ticks({ claim }: { claim: ClaimSummary }) {
  const proof = proofOf(claim);
  return <span className="ticks" title={proof.map((item) => `${item.ok ? "✓" : "○"} ${item.name}`).join("\n")}>{proof.map((item) => <Mark key={item.name} verdict={item.ok ? "holds" : "open"} />)}</span>;
}

/** The shape of a counterexample: who acts when, and where it ends. */
function Lanes({ shape }: { shape: Shape }) {
  const steps = shape.steps.slice(-14), gap = 10, height = Math.max(1, shape.lanes) * 13 + 8, width = steps.length * gap + 12;
  const y = (lane: number) => 8 + Math.max(0, lane) * 13;
  return (
    <svg viewBox={`0 0 ${width} ${height}`} width={width} height={height} aria-hidden className="shape">
      {Array.from({ length: Math.max(1, shape.lanes) }, (_, lane) => <line key={lane} x1={2} x2={width - 2} y1={y(lane)} y2={y(lane)} />)}
      {steps.map((lane, i) => {
        const last = i === steps.length - 1 && shape.bad;
        return <circle key={i} cx={8 + i * gap} cy={y(lane)} r={last ? 5.5 : 3.2} className={last ? "bad" : ""} />;
      })}
    </svg>
  );
}
