import { ASSESSMENTS, assessmentOf, gapsOf, headlineOf, refutedOnCode, scopesOf } from "./evidence";
import { Mark, look } from "./parts";
import { Draft, SeverityMark } from "./report";
import type { ClaimSummary, Index, Shape } from "./types";

const WEIGHT = { critical: 4, high: 3, medium: 2, low: 1, "": 0 };
const PRIORITY = { bug: 4, conditional: 3, unresolved: 2, stale: 1, none: 1, supported: 0, expected: 0 };
const GROUPS = [
  ["", "All claims"], ["code", "Refuted on code"], ["model", "Refuted on models only"],
  ["holds", "Holds in scope"], ["open", "Undecided"],
];
const groupOf = (claim: ClaimSummary) =>
  claim.verdict === "refuted" ? (refutedOnCode(claim) ? "code" : "model") : claim.verdict === "holds" ? "holds" : "open";

export const ALL_CLAIMS = { system: "", group: "", assessment: "", query: "", drafts: false };

export function Board({ index, filters, setFilters }: {
  index: Index; filters: typeof ALL_CLAIMS; setFilters: (filters: typeof ALL_CLAIMS) => void;
}) {
  const update = (change: Partial<typeof filters>) => setFilters({ ...filters, ...change });
  const words = filters.query.toLowerCase().split(/\s+/).filter(Boolean);
  const chosen = index.systems.filter((item) => !filters.system || item.slug === filters.system);
  const parked = chosen.reduce((n, item) => n + (item.parked ?? 0), 0);
  const claims = chosen.flatMap((system) => system.claims.map((claim) => ({ claim, system })))
    .filter(({ claim, system }) => {
      if (claim.dead || (filters.drafts && !gapsOf(claim).length)) return false;
      const text = [claim.ref, system.title, claim.title, claim.headline, claim.statement, claim.assessment?.reason].join(" ").toLowerCase();
      return words.every((word) => text.includes(word));
    });
  const assessed = claims.filter(({ claim }) => !filters.assessment || assessmentOf(claim) === filters.assessment);
  const opinions = Object.entries(ASSESSMENTS).map(([key, name]) => ({
    key, name, count: claims.filter(({ claim }) =>
      (!filters.group || groupOf(claim) === filters.group) && assessmentOf(claim) === key).length,
  })).filter(({ count }) => count > 0);
  const results = assessed.filter(({ claim }) => !filters.group || groupOf(claim) === filters.group)
    .sort(({ claim: a }, { claim: b }) =>
      PRIORITY[assessmentOf(b)] - PRIORITY[assessmentOf(a)] ||
      Number(!!gapsOf(a).length) - Number(!!gapsOf(b).length) ||
      WEIGHT[b.severity ?? ""] - WEIGHT[a.severity ?? ""]);
  return (
    <article className="board">
      <h1>Evidence by claim</h1>
      <p className="lead">One counterexample can refute a claim. To call it a bug, check whether the behavior breaks a promise to users. A passing sample only covers the cases that ran.</p>
      <div className="board-search">
        <label>System
          <select value={filters.system} onChange={(event) => update({ system: event.target.value })}>
            <option value="">All systems</option>
            {index.systems.map((item) => <option key={item.slug} value={item.slug}>{item.title}</option>)}
          </select>
        </label>
        <label>Reader assessment
          <select value={filters.assessment} onChange={(event) => update({ assessment: event.target.value })}>
            <option value="">All assessments</option>
            {Object.entries(ASSESSMENTS).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
          </select>
        </label>
        <label>Search claims
          <input type="search" value={filters.query} onChange={(event) => update({ query: event.target.value })} placeholder="ID, statement or reason" />
        </label>
        <label className="draft-filter"><input type="checkbox" checked={filters.drafts} onChange={(event) => update({ drafts: event.target.checked })} />Drafts only</label>
      </div>
      <div className="view-counts" role="group" aria-label="Filter by checker result">
        {GROUPS.map(([key, name]) => {
          const n = assessed.filter(({ claim }) => !key || groupOf(claim) === key).length;
          return <button key={key} aria-pressed={key === filters.group} onClick={() => update({ group: key })}>
            <b>{n}</b> {name}
          </button>;
        })}
      </div>
      {opinions.some(({key}) => key !== "none") && <div className="opinions" role="group" aria-label="Filter claims by interpretation">
        <div className="segments" aria-hidden="true">
          {opinions.map(({key, count}) => <span key={key} className={key} style={{flexGrow: count}} />)}
        </div>
        <div className="legend">
          {opinions.map(({key, count, name}) => <button className={key} key={key}
            aria-pressed={key === filters.assessment}
            onClick={() => update({assessment: filters.assessment === key ? "" : key})}>
            {name} <b>{count}</b>
          </button>)}
        </div>
      </div>}
      <div className="meta">
        <span role="status">{results.length} {results.length === 1 ? "claim" : "claims"} shown</span>
        {parked > 0 && <span>{parked} parked {parked === 1 ? "claim" : "claims"} excluded</span>}
        {Object.values(filters).some(Boolean) && <button onClick={() => setFilters(ALL_CLAIMS)}>Clear filters</button>}
        <span>Counts refer to claims. Several may describe one defect. Reader assessments may be AI-written.</span>
      </div>
      {results.length === 0 ? <p className="lead">No active claims match this view.</p> : <>
        <details>
          <summary>Map of results by system</summary>
          <div className="systems">{chosen.map((system) => {
            const rows = results.filter((row) => row.system === system);
            return rows.length > 0 && <div key={system.slug} className="system">
              <a href={`#/s/${system.slug}`}>{system.title}</a>
              <p className="faint">{system.source.repo.replace(/^https:\/\/(github\.com\/)?/, "")}{system.source.commit && ` at ${system.source.commit.slice(0, 8)}`}</p>
              <p className="marks">{rows.map(({ claim }) => {
                const label = `${claim.id}, ${look(claim.verdict).label}, ${ASSESSMENTS[assessmentOf(claim)]}. ${headlineOf(claim)}`;
                return <a key={claim.ref} href={`#/r/${claim.ref}`} className={look(claim.verdict).tone} title={label} aria-label={label}>{look(claim.verdict).icon}</a>;
              })}</p>
            </div>;
          })}</div>
        </details>
        {GROUPS.slice(1).map(([key, name]) => {
          const rows = results.filter(({ claim }) => groupOf(claim) === key);
          if (!rows.length) return null;
          return <section key={key}>
            <h2>{name} <span className="kind">{rows.length}</span></h2>
            {rows.map(({ claim, system }) => {
              const assessment = assessmentOf(claim);
              return <a key={claim.ref} className="row" href={`#/r/${claim.ref}`}>
                <span className="row-shape"><span><Mark verdict={claim.verdict} /> {claim.id}</span>
                  {claim.shape && <Lanes shape={claim.shape} />}
                </span>
                <span className="row-text">
                  <span className="meta"><span>{system.title}</span><Draft claim={claim} />
                    <span className={`assessment-tag ${assessment}`}>{ASSESSMENTS[assessment]}</span>
                    {(assessment === "bug" || assessment === "conditional") && <SeverityMark severity={claim.severity} />}
                  </span>
                  <span className="row-title">{headlineOf(claim)}</span>
                  {claim.assessment && assessment === claim.assessment.kind && <span className="row-impact">{claim.assessment.reason}</span>}
                  <span className="meta">{scopesOf(claim).map((text) => <span key={text}>{text}</span>)}</span>
                </span>
              </a>;
            })}
          </section>;
        })}
      </>}
    </article>
  );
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
