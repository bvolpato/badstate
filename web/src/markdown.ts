import {
  ASSESSMENTS, assessmentOf, gapsOf, headlineOf, replayCommands, scopeOf, sourceLink, subjectOf, type Scene,
} from "./evidence.ts";
import { blocks, fence, runMarkdown } from "./markdownRun.ts";
import type { Check, ClaimDetail, Sentence, Win } from "./types";

export type ClaimContext = { published: boolean; releases: Win[]; question?: string; url?: string };

const bullets = (items: string[]) => items.map((item) => `- ${item}`).join("\n");
const tableRow = (items: string[]) => `| ${items.map((text) =>
  text.replaceAll("|", "\\|").replace(/\r?\n/g, " ")).join(" | ")} |`;

function sentences(heading: string, items: Sentence[] = [], ordered = false): string {
  if (!items.length) return "";
  const lines = items.map(({ text, refs }, i) => {
    const sources = refs.map((ref) => `\`${ref}\``).join(", ");
    return `${ordered ? `${i + 1}.` : "-"} ${text}${sources ? ` (${sources})` : ""}`;
  });
  return blocks(`### ${heading}`, lines.join("\n"));
}

function checkMarkdown(check: Check, cases?: number): string {
  const review = check.review_stale ? "stale" : check.review?.verdict ?? "missing";
  const rows = check.cells.map((cell) => {
    const summary = cell.verdict === "conflict" ? "Runs disagree." : cell.outcome?.summary;
    const details = [
      cell.title, cell.outcome?.obligation?.statement, cell.refusal || summary,
      cell.required_violation && `Required violation · ${cell.required_violation}`, cell.control_error,
    ].filter(Boolean).join(" · ");
    return tableRow([cell.variant, cell.role, cell.role === "control" ? cell.expect : "", cell.verdict, details]);
  });
  return blocks(
    `### ${check.id} · ${check.title}`,
    bullets([
      `Subject · ${subjectOf(check)} (${check.engine})`,
      `Verdict · ${check.verdict} (expected ${check.expect}) · ${scopeOf(check)}`,
      `Controls · ${check.controls}`,
      `Confirming hosts per case (minimum) · ${check.confirmations}`,
      `Statement review · ${review}${check.review?.notes ? ` · ${check.review.notes}` : ""}`,
      ...(check.validated_by ? [`Trace check · ${check.validated_by}`] : []),
      ...(cases ? [`Main runs · ${cases} ${check.engine === "tlc" ? "states" : "cases"}`] : []),
      ...(check.bounds ? [`Bounds · ${check.bounds}`] : []),
      ...check.assumptions.map((text) => `Assumption · ${text}`),
    ]),
    rows.length ? ["| Variant | Role | Expected control verdict | Observed verdict | Recorded context |",
      "| --- | --- | --- | --- | --- |", ...rows].join("\n") : "No runs.",
    check.files.length ? `**Check files** · ${check.files.map(({ path }) => `\`${path}\``).join(", ")}` : "",
  );
}

function sources(claim: ClaimDetail): string {
  const anchors = claim.anchors.map(({ file, lines }) => {
    const label = `\`${file}${lines ? `:${lines}` : ""}\``;
    const link = sourceLink(claim.system.source, file, lines);
    return link ? `[${label}](<${link}>)` : label;
  });
  const excerpts = (claim.excerpts ?? []).map(({ file, lines, first, text }) =>
    blocks(`### ${file} · ${lines}`, `Excerpt starts at line ${first}.`,
      fence(text, file.split(".").pop())));
  return anchors.length || excerpts.length
    ? blocks("## Pinned source", bullets(anchors), ...excerpts) : "";
}

/** Copy one claim. Include every case in the comparison and the selected witness in full. */
export function claimMarkdown(claim: ClaimDetail, scene: Scene | undefined, context: ClaimContext, step?: number): string {
  const { system, explanation, assessment } = claim;
  const { source } = system;
  const gaps = gapsOf(claim), kind = assessmentOf(claim);
  const commands = replayCommands(claim.ref, context.published);
  const corrections = context.releases.filter((win) => win.scope_note && win.claims.includes(claim.ref));
  const severity = (kind === "bug" || kind === "conditional") && claim.severity;
  return blocks(
    `# ${claim.ref} · ${headlineOf(claim)}`,
    bullets([
      `System · ${system.title}`,
      ...(context.url ? [`Badstate page · <${context.url}>`] : []),
      `Source · ${source.type === "git" ? source.repo : source.type}${source.commit ? ` at \`${source.commit}\`` : ""}`,
      `Checker verdict · **${claim.verdict}**${gaps.length ? " (draft)" : ""}`,
      `Contract assessment · **${ASSESSMENTS[kind]}**${severity ? ` · ${severity} severity` : ""}`,
      ...(scene ? [`Selected run · \`${scene.key}\` (${scene.cell.role})`] : []),
    ]),
    ...corrections.map((win) => blocks(`## Published scope correction · ${win.id}`, win.scope_note)),
    gaps.length ? blocks("## Evidence gaps", bullets(gaps)) : "",
    claim.dead && `Withdrawn · ${claim.dead}`,
    `## Claim · ${claim.kind} · ${claim.origin}`,
    claim.statement, claim.why && `**Rationale** · ${claim.why}`,
    context.question && `**Project question** · ${context.question}`,
    claim.depends_on.length ? `**Depends on** · ${claim.depends_on.join(", ")}` : "",
    assessment && kind === assessment.kind
      ? blocks("### Contract assessment", "This opinion may be AI-written. It is separate from the checker verdict and statement review.", assessment.reason)
      : assessment ? "The earlier assessment does not apply to the current evidence." : "",
    explanation ? blocks("## Explanation", explanation.impact,
      sentences("Observations", explanation.summary), sentences("Scenario", explanation.story, true),
      sentences("Limits", explanation.limits), sentences("Possible changes", explanation.fix),
      sentences("Open questions", explanation.next)) : "",
    scene && runMarkdown(scene.check, scene.cell, step),
    "## Checks and controls",
    "Each result applies to its subject and assumptions. The expected verdict is a prediction for the whole check. Controls have their own expected verdicts. A passing control alone does not establish a general repair.",
    ...claim.checks.map((check) => checkMarkdown(check, claim.evidence.find((row) => row.check === check.id)?.cases)),
    sources(claim),
    commands && blocks("## Reproduce", context.published
      ? "Run this in a trusted copy of the results repository. The trial leaves the records unchanged."
      : "Run this in the private ledger. The check records new attempts. Add \`--try\` for a trial without recording.",
      fence(commands, "sh")),
  ) + "\n";
}
