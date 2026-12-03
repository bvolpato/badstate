import type { Cell, Check, ClaimSummary, Evidence, Source } from "./types";

export const ASSESSMENTS = {
  bug: "Likely bug",
  conditional: "Conditional",
  expected: "Expected behavior",
  unresolved: "Unresolved",
  supported: "Supported in scope",
  stale: "Stale assessment",
  none: "Not assessed",
} as const;

export const headlineOf = (claim: ClaimSummary) =>
  claim.assessment?.stale || gapsOf(claim).length ? claim.title : claim.headline || claim.title;

export function refutedOnCode(claim: ClaimSummary): boolean {
  return claim.verdict === "refuted" && claim.evidence.some((item) =>
    item.subject === "code" && item.verdict === "refuted");
}

export function gapsOf(claim: ClaimSummary): string[] {
  if (claim.gaps) return claim.gaps;
  // Older reports did not list the gaps. Check only what they recorded.
  if (!claim.evidence.length) return ["No checks are recorded."];
  return claim.evidence.flatMap((item) => {
    const gaps = [];
    if (!["holds", "refuted"].includes(item.verdict)) gaps.push("no conclusive verdict");
    if (item.controls !== "passed") gaps.push("controls missing or unsuccessful");
    if (item.review !== "faithful") gaps.push("no current faithful review");
    if (!(item.confirmations >= 2)) gaps.push("fewer than two hosts");
    return gaps.length ? [`${item.check}: ${gaps.join(", ")}.`] : [];
  });
}

export function assessmentOf(claim: ClaimSummary): keyof typeof ASSESSMENTS {
  const assessment = claim.assessment;
  if (!assessment) return "none";
  if (assessment.stale) return "stale";
  if (assessment.kind === "bug" && (!refutedOnCode(claim) || gapsOf(claim).length)) return "unresolved";
  if (assessment.kind === "supported" && (claim.verdict !== "holds" || gapsOf(claim).length)) return "unresolved";
  return assessment.kind;
}

export function subjectOf(item: Pick<Evidence, "subject">): string {
  if (item.subject === "code") return "Code";
  if (item.subject === "validated-model") return "Trace-checked model";
  return "Model";
}

export function scopeOf(item: Pick<Evidence, "strength" | "verdict">): string {
  if (item.verdict === "refuted") return "Counterexample";
  if (item.verdict !== "holds") return "Undecided";
  if (item.strength === "proved") return "Proof under stated assumptions";
  if (item.strength === "bounded") return "Holds within bounds";
  if (item.strength === "sampled") return "Holds in sample";
  return "Scope unspecified";
}

/** Keep each result next to its subject. A model proof cannot upgrade a sample of code. */
export function scopesOf(claim: ClaimSummary): string[] {
  return [...new Set(claim.evidence.map((item) =>
    `${subjectOf(item)} · ${scopeOf(item).toLowerCase()}`))];
}

export interface Scene { key: string; check: Check; cell: Cell }

export const scenesOf = (checks: Check[]): Scene[] => checks.flatMap((check) =>
  check.cells.map((cell) => ({ key: `${check.id}/${cell.variant}`, check, cell })));

export function firstScene(items: Scene[]): Scene | undefined {
  const mains = items.filter(({ cell }) => cell.role === "main");
  return items.find(({ cell }) => cell.verdict === "conflict")
    ?? mains.find(({ check, cell }) => check.subject === "code" && cell.verdict === "refuted")
    ?? mains.find(({ cell }) => cell.verdict === "refuted")
    ?? mains.find(({ check }) => check.subject === "code") ?? mains[0] ?? items[0];
}

export function sourceLink(source: Source, file: string, lines: string): string | null {
  if (source.type !== "git") return null;
  const [first, last] = lines.split("-");
  const anchor = first ? `#L${first}${last ? `-L${last}` : ""}` : "";
  return `${source.repo}/blob/${source.commit}/${file}${anchor}`;
}

export function replayCommands(ref: string, published: boolean): string {
  if (!/^[\w.-]+\/[\w.-]+$/.test(ref) || ref.startsWith("-")) return "";
  const replay = `badstate check ${ref} --force --confirm 2`;
  return published ? `badstate verify .\n${replay} --try`
    : `badstate recheck ${ref}\n${replay}\nbadstate status ${ref} --strict`;
}
