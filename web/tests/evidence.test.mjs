import assert from "node:assert/strict";
import test from "node:test";
import { assessmentOf, gapsOf, refutedOnCode, scopesOf } from "../src/evidence.ts";

const code = {
  check: "test", subject: "code", strength: "sampled", verdict: "holds",
  controls: "passed", confirmations: 2, review: "faithful",
};
const model = { ...code, check: "theorem", subject: "model", strength: "proved" };

test("each result retains its own subject and scope", () => {
  const claim = { verdict: "holds", evidence: [model, code] };
  assert.deepEqual(scopesOf(claim), ["Model · proof under stated assumptions", "Code · holds in sample"]);
  const broken = { verdict: "refuted", evidence: [{ ...model, verdict: "refuted" }, code] };
  assert.equal(refutedOnCode(broken), false);
  assert.equal(assessmentOf({ ...broken, assessment: { kind: "bug" } }), "unresolved");
});

test("a refutation alone cannot put a claim in the bug filter", () => {
  const claim = { verdict: "refuted", evidence: [{ ...code, verdict: "refuted" }] };
  assert.equal(refutedOnCode(claim), true);
  assert.equal(assessmentOf(claim), "none");
  assert.equal(assessmentOf({ ...claim, assessment: { kind: "bug", stale: true } }), "stale");
  const assessed = { ...claim, assessment: { kind: "bug", stale: false } };
  assert.equal(assessmentOf({ ...assessed, gaps: [] }), "bug");
  assert.equal(assessmentOf({ ...assessed, gaps: ["No independent reading."] }), "unresolved");
});

test("older reports with missing controls, results or confirmations stay drafts", () => {
  for (const change of [{ controls: "none" }, { verdict: "not-run" }, { confirmations: 1 }, { review: "stale" }]) {
    assert.ok(gapsOf({ evidence: [model, { ...code, ...change }] }).length);
  }
  assert.ok(gapsOf({ evidence: [] }).length);
});
