import { useState, type ReactNode } from "react";
import { Graph } from "../src/graph";
import { labFacts } from "../src/pages";
import { Code, Mark } from "../src/parts";
import type { Lab, Run, Trace, Win } from "../src/types";
import { Cube } from "./cube";
import raw from "./data.json";
import { Fleet } from "./fleet";
import { Story } from "./story";

interface Data {
  links: { repository: string; results: string };
  totals: Record<"systems" | "claims" | "holds" | "refuted" | "findings" | "attempts" | "hosts" | "controls", number>;
  foot: string;
  trace: { ref: string; trace: Trace };
  proof: { ref: string; statement: string; obligations: { id: string; uses: string[]; hosts: string[]; file: string }[] };
  walk: { name: string; path: string; note: string; text: string }[];
  lab: Lab; code: string; run: Run; wins: Win[];
}
const data = raw as unknown as Data;
const claimLink = (ref: string) => `results/index.html#/c/${ref}`;
const WORDS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"];
const word = (count: number) => WORDS[count] ?? String(count);
const Word = (count: number) => word(count).replace(/^./, (letter) => letter.toUpperCase());

function Band({ tone, id, children, title, lead }: { tone: "paper" | "night"; id?: string; children: ReactNode; title: ReactNode; lead?: ReactNode }) {
  return (
    <section className={`band ${tone}`} id={id}>
      <div className="inner">
        <div className="head"><h2>{title}</h2>{lead && <div className="lead">{lead}</div>}</div>
        {children}
      </div>
    </section>
  );
}

function Walk() {
  const [at, setAt] = useState(0);
  const file = data.walk[at];
  return (
    <div className="walk">
      <ol role="tablist">
        {data.walk.map((item, i) => (
          <li key={item.name}><button role="tab" aria-selected={i === at} onClick={() => setAt(i)}><b>{item.name}</b><span>{item.note}</span></button></li>
        ))}
      </ol>
      <div className="sheet">
        <p className="file">{file.path}</p>
        {file.path.endsWith(".md") ? <div className="prose">{file.text.split("\n\n").map((line, i) => <p key={i}>{line.split("`").map((part, j) => (j % 2 ? <code key={j}>{part}</code> : part))}</p>)}</div>
          : <Code path={file.path} text={file.text} />}
      </div>
    </div>
  );
}

function Proof() {
  const [open, setOpen] = useState("slotsHoldItems");
  const chosen = data.proof.obligations.find((item) => item.id === open) ?? data.proof.obligations[0];
  return (
    <div className="proof">
      <Graph down selected={open} onSelect={setOpen}
        nodes={data.proof.obligations.map((item) => ({ id: item.id, title: item.id, tone: "good", icon: "✓", note: `on ${item.hosts.join(", ")}` }))}
        edges={data.proof.obligations.flatMap((item) => item.uses.map((use) => ({ from: use, to: item.id })))} />
      <div className="sheet"><p className="file">{chosen.id}</p><Code path="proof.lean" text={chosen.file} /></div>
      <p className="note">Select a box to read its proof. <a href={claimLink(data.proof.ref)}>Open the claim.</a></p>
    </div>
  );
}

const minutes = (data.run.ended - data.run.started) / 60;
const work = data.run.attempts.reduce((sum, item) => sum + item.wall_ms, 0) / 60_000;
const jobs = new Set(data.run.attempts.map((item) => item.job)).size;
const lab = labFacts(data.lab);

const ENGINES = [
  ["TLA+", "reachable states of a finite model"],
  ["Lean", "theorems about explicit definitions"],
  ["Z3", "a witness or a check that none exists"],
  ["Rust and Loom", "thread schedules under modeled memory rules"],
  ["Python", "the cases a test program exercises"],
  ["Logs", "recorded events compared with model rules"],
];

const TRUST: [string, string][] = [
  ["Inspect the check.", "An engine interprets the output. A test program can check the wrong condition even if it runs successfully."],
  ["Compare known answers.", `These results include ${data.totals.controls} controls outside the search tables. A broken variant should fail. A repair should pass the same test.`],
  ["Repeat the same job.", "Each job has a digest over its inputs and tools. Publication requires agreement across hosts. They can still share a checker error."],
  ["Someone else reads it.", "A checker cannot tell whether a formula means what its sentence says. A reader who did not write it compares them."],
  ["Check the contract.", "Replay the failure on pinned code. Before calling it a bug, check that the input is allowed and the behavior breaks a promise."],
  ["Inspect the theorem.", "For Lean proofs, badstate checks the types and axioms and uses the Lean kernel and an independent kernel."],
];

const LIMITS = [
  "It does not prove that your program is correct. It checks the claims that you and your agents write.",
  "A sample can miss inputs. A finite search covers only the stated bounds. A theorem depends on its definitions and assumptions.",
  "A model can leave something out. That is why a finding needs a replay on real code.",
  "Agents wrote the models and proofs here, and the reader was an agent too. Controls and logs catch mistakes, and cannot catch all of them.",
  "A repeat run on similar hardware can miss failures on other architectures.",
];

const START = `git clone ${data.links.repository} && cd badstate
uv sync
uv run badstate check BS-003       # Z3, on your machine
uv run badstate check BS-001       # Lean proof
pnpm -C web install && pnpm -C web build
uv run badstate serve              # claims, traces, and proofs`;

export function Landing() {
  return (
    <>
      <header className="top">
        <a href="#top" className="logo"><img src="logo-dark.svg" alt="badstate" height={40} /></a>
        <nav><a href="#how">How it works</a><a href="#trust">Trust</a><a href="results/index.html">Results</a><a href={data.links.repository}>GitHub</a></nav>
      </header>
      <main id="top">
        <Story trace={data.trace.trace} claim={claimLink(data.trace.ref)} hero={<>
          <h1>Find the state your tests <em>never reach.</em></h1>
          <p>Point badstate at a repository. With your coding agent, turn a rule into a claim. Test it on pinned code, explore a finite model, or check a proof.</p>
          <p className="cta"><a className="button" href={data.links.repository}>Get badstate</a><a className="button plain" href="results/index.html">See the results</a></p>
        </>} />

        <Band tone="paper" id="how" title="From a sentence to a verdict" lead={<p>Start with a rule the program is meant to follow. Choose a check that could expose a failure. The ledger keeps the statement, the check and its results together.</p>}>
          <Walk />
          <dl className="engines">{ENGINES.map(([name, text]) => <div key={name}><dt>{name}</dt><dd>{text}</dd></div>)}</dl>
        </Band>

        <Band tone="night" title="Which memory orderings prevent a race?" lead={<p>Each point is a choice for the queue below. TLC checks a model. Loom runs the Rust queue. {Word(lab.safe.length)} of {data.lab.points.length} choices pass both checks within the <a href={claimLink(`${data.lab.system}/${data.lab.checks[0].split("/")[0]}`)}>tested bounds</a>. Neither check covers load buffering.</p>}>
          <Cube lab={data.lab} code={data.code} claim={`results/index.html#/lab/${data.lab.system}/0`} />
        </Band>

        <Band tone="paper" title="What holds at every capacity?" lead={<p>For any positive capacity, Lean proves that the queue model preserves item order and never overwrites an occupied slot. It assumes visible writes and counters that never wrap. The arrows show which theorems depend on others.</p>}>
          <Proof />
        </Band>

        <Band tone="night" id="fleet" title="Repeat the same check across machines" lead={<p>The controller assigns jobs to local or remote workers. Each worker records how it ran the job. After an interruption, the controller can recover saved results if the workers are reachable and their files are intact.</p>}>
          <Fleet run={data.run} />
          <p className="count"><b>{jobs}</b> jobs, <b>{data.run.attempts.length}</b> runs, <b>{word(data.run.hosts.length)}</b> machines, <b>{minutes.toFixed(1)}</b> minutes elapsed. Individual run times add up to {Math.round(work)} minutes.</p>
        </Band>

        <Band tone="paper" id="trust" title="How to judge the evidence" lead={<p>Ask what ran, what could have made the check fail, and what the result says about the program.</p>}>
          <div className="trust">{TRUST.map(([head, text]) => <div key={head}><h3>{head}</h3><p>{text}</p></div>)}</div>
          <div className="limits"><h3>What it does not do</h3><ul>{LIMITS.map((text) => <li key={text}>{text}</li>)}</ul></div>
        </Band>

        <Band tone="paper" id="results" title="Published results" lead={<p>Of {data.totals.claims} claims across {word(data.totals.systems)} systems, {data.totals.holds} hold within their stated scope and {data.totals.refuted} are refuted. Of the refuted claims, {data.totals.findings} have counterexamples on code. Open a release for its evidence and replay instructions.</p>}>
          <div className="wins">{data.wins.map((win) => (
            <article key={win.id}>
              <h3>{win.page ? <a href={`${data.links.results}/tree/main/${win.page}`}>{win.title}</a> : win.title}</h3>
              <div>
                <p>{win.headline}</p>
                <p className="small"><b>Scope and limits</b> · {win.limits}</p>
                <p className="small refs">{win.claims.map((ref) => <a key={ref} href={claimLink(ref)}><Mark verdict={win.verdicts[ref]} /> {ref.split("/")[1]}</a>)}</p>
              </div>
            </article>
          ))}</div>
        </Band>

        <Band tone="night" id="start" title="Run it">
          <div className="start">
            <Code path="run.sh" text={START} />
            <div>
              <p>The commands run the bundled examples. For your own project, use <code>uv run badstate start OWNER/REPO</code> or supply a folder. Open the private ledger with your coding agent and follow the <a href={`${data.links.repository}/blob/main/docs/DRIVE.md`}>guide</a>.</p>
              <p className="cta"><a className="button" href={data.links.repository}>badstate on GitHub</a><a className="button plain" href={data.links.results}>All results</a></p>
            </div>
          </div>
          <p className="foot">{data.foot} <a href="THIRD-PARTY.txt">Third-party licenses.</a></p>
        </Band>
      </main>
    </>
  );
}
