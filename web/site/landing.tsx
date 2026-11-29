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
      <div className="sheet"><p className="file">{chosen.id}.lean</p><Code path="proof.lean" text={chosen.file} /></div>
      <p className="note">Select a box to read its proof. <a href={claimLink(data.proof.ref)}>Open the claim.</a></p>
    </div>
  );
}

const minutes = (data.run.ended - data.run.started) / 60;
const work = data.run.attempts.reduce((sum, item) => sum + item.wall_ms, 0) / 60_000;
const jobs = new Set(data.run.attempts.map((item) => item.job)).size;
const lab = labFacts(data.lab);

const ENGINES = [
  ["TLA+", "every schedule within bounds"],
  ["Lean", "every case, checked by two kernels"],
  ["Z3", "every machine integer of one width"],
  ["Rust and Loom", "the real code, under every schedule"],
  ["Python", "whole programs, with a replay"],
  ["Logs", "does the real program follow the model?"],
];

const TRUST: [string, string][] = [
  ["Only a checker decides.", "An agent writes sentences, models, and proofs. A worker reports files and exit codes. Neither can write a verdict."],
  ["Every check must fail on purpose.", `There are ${data.totals.controls} controls with known answers. If a broken variant passes, the check proves nothing.`],
  ["Two machines must agree.", "Each job has a digest over its inputs and tools. Two machines that disagree are a fault in badstate, and not a result."],
  ["Someone else reads it.", "A checker cannot tell whether a formula means what its sentence says. A reader who did not write it compares them."],
  ["A model is not the code.", "Each verdict says what it is about. Only a failure on real code is a finding."],
  ["Proofs face three judges.", "An audit of types and axioms, the Lean kernel, and a second kernel in another language."],
];

const LIMITS = [
  "It does not prove that your program is correct. It checks the claims that you and your agents write.",
  "Bounded means bounded. Two slots and three items are not all sizes. Each claim shows its bounds.",
  "A model can leave something out. That is why a finding needs a replay on real code.",
  "Agents wrote the models and proofs here, and the reader was an agent too. Controls and logs catch mistakes, and cannot catch all of them.",
  "All machines so far are arm64.",
];

const START = `git clone ${data.links.repository} && cd badstate
uv sync
uv run badstate check BS-003       # Z3, on your machine
uv run badstate check BS-001       # Lean, with two kernels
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
          <p>badstate turns the rules that your code relies on into claims that can be false. Then it searches every state for the run that breaks one.</p>
          <p className="cta"><a className="button" href={data.links.repository}>Get badstate</a><a className="button plain" href="results/index.html">See the results</a></p>
        </>} />

        <Band tone="paper" id="how" title="From a sentence to a verdict" lead={<p>Your coding agent maps a repository, and writes each rule that it relies on as one sentence that can be false. A checker tries to refute it. Each result stays in Git, next to the files that made it.</p>}>
          <Walk />
          <dl className="engines">{ENGINES.map(([name, text]) => <div key={name}><dt>{name}</dt><dd>{text}</dd></div>)}</dl>
        </Band>

        <Band tone="night" title={<>All {data.lab.points.length} answers, and not an&nbsp;opinion</>} lead={<p>How weak can the memory orderings of a lock-free queue be? There are {data.lab.points.length} choices. A weak-memory model and the real Rust code checked each one, and they agree on {lab.agree === data.lab.points.length ? "every one" : `${lab.agree} of them`}. {Word(lab.safe.length)} are safe.</p>}>
          <Cube lab={data.lab} code={data.code} claim={`results/index.html#/lab/${data.lab.system}/0`} />
        </Band>

        <Band tone="paper" title={`${Word(data.proof.obligations.length)} parts, one proof`} lead={<p>A model checker covers some sizes. This Lean proof covers every size of the queue. Each box is a file of its own, so machines check the parts in any order.</p>}>
          <Proof />
        </Band>

        <Band tone="night" id="fleet" title="One brain, many machines" lead={<p>One controller on your laptop leases jobs over SSH. A worker is one Python file that installs pinned tools and runs each job in a sandbox. Stop any part, and a new controller goes on from what the machines have.</p>}>
          <Fleet run={data.run} />
          <p className="count"><b>{jobs}</b> jobs, <b>{data.run.attempts.length}</b> runs, <b>{word(data.run.hosts.length)}</b> machines, <b>{minutes.toFixed(1)}</b> minutes. The runs took {Math.round(work)} minutes in total.</p>
        </Band>

        <Band tone="paper" id="trust" title="Why you can believe it" lead={<p>badstate does not trust the agent that writes a claim. It does not trust one machine, one kernel, or itself.</p>}>
          <div className="trust">{TRUST.map(([head, text]) => <div key={head}><h3>{head}</h3><p>{text}</p></div>)}</div>
          <div className="limits"><h3>What it does not do</h3><ul>{LIMITS.map((text) => <li key={text}>{text}</li>)}</ul></div>
        </Band>

        <Band tone="paper" id="results" title="What it found" lead={<p>{data.totals.claims} claims about {word(data.totals.systems)} systems. {data.totals.holds} hold, and {data.totals.refuted} are refuted. {data.totals.attempts.toLocaleString("en-US")} checker runs on {word(data.totals.hosts)} machines support this. Each published result has scripts that check it again without badstate.</p>}>
          <div className="wins">{data.wins.map((win) => (
            <article key={win.id}>
              <h3>{win.page ? <a href={`${data.links.results}/tree/main/${win.page}`}>{win.title}</a> : win.title}</h3>
              <div>
                <p>{win.headline}</p>
                <p className="small refs">{win.claims.map((ref) => <a key={ref} href={claimLink(ref)}><Mark verdict={win.verdicts[ref]} /> {ref.split("/")[1]}</a>)}</p>
              </div>
            </article>
          ))}</div>
        </Band>

        <Band tone="night" id="start" title="Run it">
          <div className="start">
            <Code path="run.sh" text={START} />
            <div>
              <p>Then ask your coding agent to take a role. <code>badstate brief breaker BS-001</code> prints all that it needs.</p>
              <p className="cta"><a className="button" href={data.links.repository}>badstate on GitHub</a><a className="button plain" href={data.links.results}>All results</a></p>
            </div>
          </div>
          <p className="foot">{data.foot} <a href="THIRD-PARTY.txt">Third-party licenses.</a></p>
        </Band>
      </main>
    </>
  );
}
