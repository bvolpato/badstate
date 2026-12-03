import assert from "node:assert/strict";
import test from "node:test";
import { firstScene, scenesOf } from "../src/evidence.ts";
import { claimMarkdown } from "../src/markdown.ts";

const main = {
  variant: "main", role: "main", verdict: "refuted",
  changes: { constants: [{ name: "n", after: 2 }] },
  outcome: {
    verdict: "refuted", summary: "A | B\nC", counterexample: { expected: null, actual: "null" },
    trace: { violated: "equal", steps: [
      { index: 1, state: { n: 2, old: "x", value: 0 } },
      { index: 2, state: { n: 2, value: "9223372036854775807" } },
    ] },
  },
};
const control = {
  variant: "control:changed", role: "control", verdict: "holds", expect: "holds",
  changes: { patch: [{ file: "rule.py", find: "n", replace: "n+1" }] },
  outcome: { verdict: "holds", strength: "sampled", summary: "Two cases passed." },
};
const check = {
  id: "test", title: "Check", engine: "python", subject: "code", verdict: "refuted", expect: "refuted",
  controls: "passed", confirmations: 2, assumptions: [], cells: [main, control], files: [],
};
const claim = {
  ref: "toy/T-001", system: { title: "Toy", source: { type: "inline" } },
  title: "Rule", statement: "Both values agree.", kind: "invariant", origin: "implied",
  verdict: "refuted", gaps: [], evidence: [check], checks: [check], anchors: [], depends_on: [],
};
const scenes = scenesOf(claim.checks);
const local = { published: false, releases: [] };
const jsonBlocks = (md) => Array.from(md.matchAll(/^```json\n([\s\S]*?)\n```$/gm), (m) => JSON.parse(m[1]));

test("changing the selected run keeps the comparison but replaces the evidence", () => {
  const md = claimMarkdown(claim, firstScene(scenes), local);
  const other = claimMarkdown(claim, scenes[1], local);
  const comparison = (text) => text.split("## Checks and controls")[1];
  assert.equal(comparison(md), comparison(other));
  assert.match(comparison(md), /A \\\| B C/);
  assert.deepEqual(jsonBlocks(md).at(-1), main.outcome.counterexample);
  const trace = md.split("```jsonl\n")[1].split("\n```")[0].split("\n").map(JSON.parse);
  assert.deepEqual(trace[1].changes, { value: "9223372036854775807" });
  assert.deepEqual(trace[1].removed, ["old"]);
  assert.deepEqual(jsonBlocks(other), [{ constants: { n: 2 } }, { appliedEdits: control.changes.patch }]);
});

test("published Markdown preserves corrections, draft status and embedded fences", () => {
  const item = { ...claim, gaps: ["Partial reading."], assessment: { kind: "bug", reason: "Obsolete.", stale: true },
    excerpts: [{ file: "notes.md", first: 1, lines: "1-3", text: "```\na\n```" }] };
  const releases = [{ claims: [item.ref], id: "W-001", scope_note: "Limited to a sample." }];
  const md = claimMarkdown(item, scenes[0], { published: true, releases });
  assert.match(md, /Stale assessment/);
  assert.doesNotMatch(md, /Likely bug|Obsolete\./);
  assert.match(md, /Limited to a sample\./);
  assert.match(md, /Partial reading\./);
  assert.match(md, /````md\n```\na\n```\n````/);
  assert.match(md, /badstate verify \.\nbadstate check toy\/T-001 --force --confirm 2 --try/);
});
