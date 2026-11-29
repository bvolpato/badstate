import { useState } from "react";
import { seconds, sourceLink } from "./data";
import { Graph } from "./graph";
import { Badge, Mark, Prose, look } from "./parts";
import type { ClaimSummary, Index, Lab, LabPoint, Run, RunAttempt, System } from "./types";

const strongest = (claim: ClaimSummary) =>
  claim.evidence.map((item) => `${item.strength ?? item.verdict}, ${item.subject}`).join("; ");

export function Overview({ index }: { index: Index }) {
  const [query, setQuery] = useState("");
  const claims = index.systems.flatMap((system) => system.claims);
  const findings = claims.filter((claim) => claim.finding);
  const tally = (verdict: string) => claims.filter((claim) => claim.verdict === verdict).length;
  const hosts = new Set(index.runs.flatMap((run) => run.hosts));
  const attempts = index.runs.reduce((sum, run) => sum + run.attempts.length, 0);
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const matches = (...texts: string[]) => words.every((word) => texts.some((text) => text.toLowerCase().includes(word)));
  const wins = index.wins.filter((win) => matches(win.title, win.headline, win.kind, ...win.claims));
  const systems = index.systems
    .map((system) => ({ system, claims: system.claims.filter((claim) => matches(claim.ref, claim.title, claim.statement, claim.verdict, system.title)) }))
    .filter((item) => item.claims.length > 0);
  return (
    <article>
      <h1>{index.live ? "What we know" : "Results"}</h1>
      <p className="lead">
        {claims.length} claims about {index.systems.length} systems. {tally("holds")} hold, and {tally("refuted")} are
        refuted{findings.length > 0 && <>, {findings.length} of them on real code</>}. {attempts.toLocaleString("en-US")} checker runs on {hosts.size} machines support this.
      </p>
      <input className="search" type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search claims and results" aria-label="Search claims and results" />
      {index.live && findings.length > 0 && (
        <section>
          <h2>Findings on real code</h2>
          {findings.map((claim) => (
            <div key={claim.ref} className="finding">
              <h3><Mark verdict="refuted" /> <a href={`#/c/${claim.ref}`}>{claim.title}</a> <span className="faint">{claim.ref}</span></h3>
              <p><Prose text={claim.statement} /> <em>This is false.</em></p>
            </div>
          ))}
        </section>
      )}
      {!index.live && wins.length > 0 && (
        <section>
          <h2>Published</h2>
          {wins.map((win) => (
            <div key={win.id} className="found">
              <h3>{win.title}</h3>
              <div><p>{win.headline}</p>
                <p className="meta">{win.claims.map((ref) => <a key={ref} href={`#/c/${ref}`}><Mark verdict={win.verdicts[ref]} /> {ref.split("/")[1]}</a>)}</p></div>
            </div>
          ))}
        </section>
      )}
      {systems.map(({ system, claims: shown }) => (
        <section key={system.slug}>
          <h2><a href={`#/s/${system.slug}`}>{system.title}</a> <span className="kind">{system.kind}</span></h2>
          <p><Prose text={system.summary} /></p>
          <ClaimTable claims={shown} />
          {system.labs.map((lab, i) => <p key={i}><a href={`#/lab/${system.slug}/${i}`}>Lab: {lab.title}</a></p>)}
        </section>
      ))}
      {words.length > 0 && systems.length === 0 && wins.length === 0 && <p className="faint">Nothing matches.</p>}
      {index.live && (
        <section>
          <h2>What needs attention</h2>
          {index.next.length === 0 ? <p className="faint">Nothing.</p> : (
            <table className="cells"><tbody>{index.next.slice(0, 25).map((row, i) => (
              <tr key={i}><td className="num">{row.urgency}</td><td><a href={`#/c/${row.ref.split(" ")[0]}`}>{row.ref}</a></td><td>{row.text}</td></tr>
            ))}</tbody></table>
          )}
        </section>
      )}
    </article>
  );
}

function ClaimTable({ claims }: { claims: ClaimSummary[] }) {
  return (
    <table className="cells claims">
      <tbody>{claims.map((claim) => (
        <tr key={claim.ref} onClick={() => { window.location.hash = `#/c/${claim.ref}`; }}>
          <td className="id">{claim.id}</td>
          <td><Badge verdict={claim.verdict} /></td>
          <td><a href={`#/c/${claim.ref}`}>{claim.title}</a></td>
          <td className="faint">{strongest(claim)}</td>
          <td className="faint num">{Math.min(...claim.evidence.map((item) => item.confirmations))} hosts</td>
        </tr>
      ))}</tbody>
    </table>
  );
}

export function SystemPage({ system }: { system: System }) {
  const [part, setPart] = useState("");
  const { atlas } = system;
  const component = atlas.components.find((item) => item.id === part);
  const linked = system.claims.some((claim) => claim.depends_on.length > 0);
  return (
    <article>
      <p className="crumbs"><a href="#/">systems</a></p>
      <h1>{system.title} <span className="kind">{system.kind}</span></h1>
      <p className="lead"><Prose text={system.summary} /></p>
      {system.source.type === "git" && (
        <p className="anchors">Source: <a href={`${system.source.repo}/tree/${system.source.commit}`} target="_blank" rel="noreferrer">
          {system.source.repo.replace("https://github.com/", "")} at {system.source.commit.slice(0, 10)}</a></p>
      )}
      <section>
        <h2>Atlas</h2>
        <Graph selected={part} onSelect={(id) => setPart(id === part ? "" : id)}
          nodes={atlas.components.map((item) => ({ id: item.id, title: item.title, note: item.kind }))}
          edges={atlas.edges} />
        {component ? (
          <div className="component">
            <h3>{component.title}</h3>
            <p><Prose text={component.summary} /> {component.source && (() => {
              const link = sourceLink(system.source, component.source.file, component.source.lines);
              const text = `${component.source.file}${component.source.lines ? `:${component.source.lines}` : ""}`;
              return link ? <a href={link} target="_blank" rel="noreferrer">{text}</a> : <code>{text}</code>;
            })()}</p>
            {atlas.state.filter((item) => item.owner === part).map((item) => (
              <p key={item.id} className="faint">State: {item.title}{item.durable ? " (durable)" : ""}</p>
            ))}
            <ul>{atlas.actions.filter((item) => item.component === part).map((item) => (
              <li key={item.id}>{item.title}{item.source && <> <code>{item.source.file}:{item.source.lines}</code></>}</li>
            ))}</ul>
          </div>
        ) : <p className="faint">Select a part to see its state and its steps.</p>}
        {atlas.faults.length > 0 && <><h3>What can go wrong</h3><ul>{atlas.faults.map((fault) => <li key={fault}>{fault}</li>)}</ul></>}
      </section>
      <section>
        <h2>Claims</h2>
        {linked && (
          <Graph nodes={system.claims.map((claim) => ({
            id: claim.id, title: claim.id, note: claim.title, tone: look(claim.verdict).tone,
            icon: look(claim.verdict).icon, href: `#/c/${claim.ref}`,
          }))} edges={system.claims.flatMap((claim) => claim.depends_on.map((id) => ({ from: id, to: claim.id })))} />
        )}
        <ClaimTable claims={system.claims} />
      </section>
      {system.labs.map((lab, i) => <p key={i}><a href={`#/lab/${system.slug}/${i}`}>Lab: {lab.title}</a></p>)}
    </article>
  );
}

export function labFacts(lab: Lab) {
  const axes = Object.keys(lab.axes);
  const strength = (point: LabPoint) => axes.filter((axis) => point.point[axis] === lab.axes[axis][1]).length;
  const verdictOf = (point: LabPoint) => {
    const all = new Set(lab.checks.map((check) => point.verdicts[check] ?? "not-run"));
    return all.size === 1 ? [...all][0] : "conflict";
  };
  const safe = lab.points.filter((point) => verdictOf(point) === "holds");
  const least = Math.min(...safe.map(strength));
  return {
    axes, strength, verdictOf, safe, least,
    minimal: safe.filter((point) => strength(point) === least),
    agree: lab.points.filter((point) => verdictOf(point) !== "conflict").length,
  };
}

/** Every choice as one mark. A row has the choices with the same number of strong orderings. */
export function Lattice({ lab, matches = () => true }: { lab: Lab; matches?: (point: LabPoint) => boolean }) {
  const { axes, strength, verdictOf, minimal } = labFacts(lab);
  const [hover, setHover] = useState<LabPoint | null>(null);
  const rows: LabPoint[][] = Array.from({ length: axes.length + 1 }, () => []);
  for (const point of lab.points) rows[strength(point)].push(point);
  const width = 1040, rowHeight = 62, left = 108;
  const place = (point: LabPoint) => {
    const row = strength(point), column = rows[row].indexOf(point);
    const gap = (width - left - 10) / 20;
    return { x: left + (width - left) / 2 + (column - (rows[row].length - 1) / 2) * gap, y: 30 + row * rowHeight };
  };
  const shown = hover ?? minimal[0] ?? null;
  const neighbors = shown ? lab.points.filter((point) => axes.filter((axis) => point.point[axis] !== shown.point[axis]).length === 1) : [];
  return (
    <>
      <div className="lanes">
        <svg viewBox={`0 0 ${width} ${rows.length * rowHeight + 6}`} style={{ width: "100%" }} role="img" aria-label="All choices by strength">
          {rows.map((_, row) => (
            <text key={row} x={0} y={34 + row * rowHeight} className="lane-name">{row} strong</text>
          ))}
          {shown && neighbors.map((point, i) => {
            const a = place(shown), b = place(point);
            return <line key={i} x1={a.x} y1={a.y} x2={b.x} y2={b.y} className="edge" />;
          })}
          {lab.points.map((point, i) => {
            const { x, y } = place(point), verdict = verdictOf(point), { tone, icon } = look(verdict);
            return (
              <g key={i} className={`dot ${tone} ${matches(point) ? "" : "later"} ${minimal.includes(point) ? "minimal" : ""} ${point === shown ? "now" : ""}`}
                onMouseEnter={() => setHover(point)} onFocus={() => setHover(point)} tabIndex={0}>
                <rect x={x - 22} y={y - 26} width={44} height={52} className="hit" />
                <circle cx={x} cy={y} r={minimal.includes(point) ? 13 : 10} />
                <text x={x} y={y + 5} textAnchor="middle">{icon}</text>
              </g>
            );
          })}
        </svg>
      </div>
      {shown && (
        <div className="scroll"><table className="cells">
          <thead><tr>{axes.map((axis) => <th key={axis}>{axis}</th>)}{lab.checks.map((check) => <th key={check}>{check}</th>)}</tr></thead>
          <tbody><tr>
            {axes.map((axis) => <td key={axis}>{shown.point[axis] === lab.axes[axis][1] ? <b>{shown.point[axis]}</b> : shown.point[axis]}</td>)}
            {lab.checks.map((check) => <td key={check}><Mark verdict={shown.verdicts[check] ?? "not-run"} /> {look(shown.verdicts[check] ?? "not-run").label}</td>)}
          </tr></tbody>
        </table></div>
      )}
      <p className="faint">{minimal.includes(shown!) ? "This is the weakest safe choice. " : ""}Lines go to the choices that differ in one place. Point at a mark to see its choice.</p>
    </>
  );
}

export function LabPage({ lab }: { lab: Lab }) {
  const { axes, safe, least, agree } = labFacts(lab);
  const [fixed, setFixed] = useState<Record<string, string>>({});
  const matches = (point: LabPoint) => Object.entries(fixed).every(([axis, value]) => point.point[axis] === value);
  return (
    <article>
      <p className="crumbs"><a href="#/">systems</a> / <a href={`#/s/${lab.system}`}>{lab.system}</a></p>
      <h1>{lab.title}</h1>
      <p className="lead"><Prose text={lab.summary} /> {safe.length} of {lab.points.length} choices are safe. The weakest safe choice
        has {least} strong {least === 1 ? "value" : "values"}.{lab.checks.length > 1 && ` ${lab.checks.length} checkers agree on ${agree} of ${lab.points.length} points.`}</p>
      <div className="filters">
        {axes.map((axis) => (
          <label key={axis}>{axis}
            <select value={fixed[axis] ?? ""} onChange={(event) => {
              const next = { ...fixed };
              if (event.target.value) next[axis] = event.target.value; else delete next[axis];
              setFixed(next);
            }}>
              <option value="">any</option>
              {lab.axes[axis].map((value) => <option key={value}>{value}</option>)}
            </select>
          </label>
        ))}
      </div>
      <Lattice lab={lab} matches={matches} />
      <details><summary>All points as a table</summary>
        <div className="scroll"><table className="cells">
          <thead><tr>{axes.map((axis) => <th key={axis}>{axis}</th>)}{lab.checks.map((check) => <th key={check}>{check}</th>)}</tr></thead>
          <tbody>{lab.points.filter(matches).map((point, i) => (
            <tr key={i}>{axes.map((axis) => <td key={axis}>{point.point[axis]}</td>)}{lab.checks.map((check) => <td key={check}>{look(point.verdicts[check] ?? "not-run").label}</td>)}</tr>
          ))}</tbody>
        </table></div>
      </details>
    </article>
  );
}

const STATE: Record<string, { verdict: string; label: string }> = {
  published: { verdict: "holds", label: "published" }, approved: { verdict: "holds", label: "approved" },
  ready: { verdict: "holds", label: "ready for your approval" }, held: { verdict: "partial", label: "held back" },
  open: { verdict: "open", label: "evidence incomplete" },
};

export function WinsPage({ index }: { index: Index }) {
  return (
    <article>
      <h1>Wins</h1>
      <p className="lead">The results that matter most. A win points at claims and adds no evidence. {index.live
        ? "It can leave this machine only when every gate passes and a person approves it."
        : "Every gate passed for each of them, and a person approved it."}</p>
      {index.wins.map((win) => (
        <section key={win.id} className="win">
          <h2>{win.title} <span className="kind">{win.kind}, {win.rank}</span></h2>
          <p className="meta"><Badge verdict={STATE[win.state].verdict} label={STATE[win.state].label} />{index.live && <span>{win.id}</span>}<span>{win.date}</span>
            {win.claims.map((ref) => <a key={ref} href={`#/c/${ref}`}><Mark verdict={win.verdicts[ref]} /> {ref}</a>)}</p>
          <p className="lead">{win.headline}</p>
          <p>{win.impact}</p>
          <p className="bounds"><b>We learned.</b> {win.lesson}</p>
          <p className="bounds"><b>Limits.</b> {win.limits}</p>
          <p className="gates">{win.gates.map((gate) => (
            <span key={gate.name} title={gate.detail}><Mark verdict={gate.passed ? "holds" : "open"} /> {gate.name}</span>
          ))}</p>
          {win.gates.filter((gate) => !gate.passed && gate.name !== "approved").map((gate) => (
            <p key={gate.name} className="faint">{gate.name}: {gate.detail}</p>
          ))}
        </section>
      ))}
      {index.live && <p className="faint">Approve at a terminal with <code>badstate approve</code>, then run <code>badstate publish</code>.</p>}
    </article>
  );
}

export function FleetPage({ index }: { index: Index }) {
  const [chosen, setChosen] = useState("");
  const biggest = [...index.runs].sort((a, b) => b.hosts.length - a.hosts.length || b.attempts.length - a.attempts.length)[0];
  const run = index.runs.find((item) => item.run_id === chosen) ?? biggest;
  if (!run) return <p className="empty">No run yet.</p>;
  const work = run.attempts.reduce((sum, attempt) => sum + attempt.wall_ms, 0);
  return (
    <article>
      <h1>Fleet</h1>
      <p className="lead">One controller leases jobs to hosts. Each bar is one run of a job on one host. Host names are aliases.</p>
      <div className="filters"><label>run
        <select value={run.run_id} onChange={(event) => setChosen(event.target.value)}>
          {index.runs.map((item) => (
            <option key={item.run_id} value={item.run_id}>{item.run_id}: {item.attempts.length} runs on {item.hosts.length} hosts</option>
          ))}
        </select></label></div>
      <p>{new Set(run.attempts.map((item) => item.job)).size} jobs, with {run.attempts.length} runs on {run.hosts.length} hosts, in {seconds((run.ended - run.started) * 1000)}. The runs took {seconds(work)} in total.</p>
      <Timeline run={run} />
      <HostTable run={run} />
    </article>
  );
}

export function Timeline({ run }: { run: Run }) {
  const [hover, setHover] = useState<RunAttempt | null>(null);
  const width = 1040, left = 70, lane = 11;
  const span = Math.max(0.001, run.ended - run.started);
  const x = (at: number) => left + ((at - run.started) / span) * (width - left - 8);
  // Put jobs that overlap on one host into separate lanes.
  const rows: { host: string; lanes: RunAttempt[][] }[] = run.hosts.map((host) => {
    const lanes: RunAttempt[][] = [];
    for (const attempt of run.attempts.filter((item) => item.host === host)) {
      const free = lanes.find((items) => {
        const last = items[items.length - 1];
        return last.started + last.wall_ms / 1000 <= attempt.started;
      });
      if (free) free.push(attempt); else lanes.push([attempt]);
    }
    return { host, lanes };
  });
  let top = 8;
  const placed = rows.map((row) => {
    const start = top;
    top += Math.max(22, row.lanes.length * lane) + 10;
    return { ...row, start };
  });
  const ticks = [0, 0.25, 0.5, 0.75, 1];
  return (
    <>
      <div className="lanes">
        <svg viewBox={`0 0 ${width} ${top + 18}`} style={{ width: "100%" }} role="img" aria-label="Jobs by host over time">
          {ticks.map((tick) => (
            <g key={tick}>
              <line x1={x(run.started + span * tick)} x2={x(run.started + span * tick)} y1={0} y2={top} className="grid" />
              <text x={x(run.started + span * tick)} y={top + 13} textAnchor={tick === 1 ? "end" : tick === 0 ? "start" : "middle"} className="number">{seconds(span * tick * 1000)}</text>
            </g>
          ))}
          {placed.map((row) => (
            <g key={row.host}>
              <text x={0} y={row.start + 15} className="lane-name">{row.host}</text>
              {row.lanes.map((items, i) => items.map((attempt, j) => (
                <rect key={`${i}-${j}`} className={`bar ${look(attempt.verdict).tone} ${hover === attempt ? "now" : ""}`}
                  x={x(attempt.started)} y={row.start + i * lane} rx={2} height={lane - 2}
                  width={Math.max(3, x(attempt.started + attempt.wall_ms / 1000) - x(attempt.started) - 1)}
                  onMouseEnter={() => setHover(attempt)} onMouseLeave={() => setHover(null)} />
              )))}
            </g>
          ))}
        </svg>
      </div>
      <p className="tip">{hover
        ? <><Mark verdict={hover.verdict} /> <b>{hover.ref}</b> {hover.check} {hover.variant}, {seconds(hover.wall_ms)} on {hover.host} ({hover.platform})</>
        : <span className="legend"><i className="holds" /> holds <i className="refuted" /> refuted <i className="inconclusive" /> inconclusive. A refuted control is a success: the check saw the fault.</span>}</p>
    </>
  );
}

function HostTable({ run }: { run: Run }) {
  return (
    <table className="cells">
      <thead><tr><th>host</th><th>platform</th><th>runs</th><th>run time</th><th>median run</th></tr></thead>
      <tbody>{run.hosts.map((host) => {
        const mine = run.attempts.filter((item) => item.host === host);
        const times = mine.map((item) => item.wall_ms).sort((a, b) => a - b);
        return (
          <tr key={host}><td>{host}</td><td>{mine[0].platform}</td><td className="num">{mine.length}</td>
            <td className="num">{seconds(times.reduce((a, b) => a + b, 0))}</td><td className="num">{seconds(times[Math.floor(times.length / 2)])}</td></tr>
        );
      })}</tbody>
    </table>
  );
}

export function Graveyard({ index }: { index: Index }) {
  const claims = index.systems.flatMap((system) => system.claims).filter((claim) => claim.dead || (claim.verdict === "refuted"));
  return (
    <article>
      <h1>Graveyard</h1>
      <p className="lead">Claims that turned out to be false, and claims that died for another reason. A false claim with a clear counterexample is a result.</p>
      {claims.map((claim) => (
        <div key={claim.ref} className="finding">
          <h3><Mark verdict={claim.verdict} /> <a href={`#/c/${claim.ref}`}>{claim.title}</a> <span className="faint">{claim.ref}</span></h3>
          <p><Prose text={claim.statement} /></p>
          <p className="faint">{claim.dead || `Refuted: ${strongest(claim)}`}</p>
        </div>
      ))}
    </article>
  );
}
