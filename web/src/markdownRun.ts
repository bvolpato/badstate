import type { Cell, Check, Exhibit, Trace } from "./types";

export function fence(value: string, language = ""): string {
  const width = (value.match(/`+/g) ?? []).reduce((n, marks) => Math.max(n, marks.length + 1), 3);
  const marks = "`".repeat(width);
  const hint = /^[\w.+#-]+$/.test(language) ? language : "";
  return `${marks}${hint}\n${value}${value.endsWith("\n") ? "" : "\n"}${marks}`;
}

const json = (value: unknown) => fence(JSON.stringify(value, null, 2), "json");
export const blocks = (...parts: (string | undefined)[]) => parts.filter(Boolean).join("\n\n");

function traceMarkdown(trace: Trace): string {
  const steps = trace.steps.map((step, i) => {
    const { index, actor, action, text, state, source } = step;
    const event = { index, actor, action, text, observes: source || undefined };
    if (!i) return { ...event, state };
    const prior = trace.steps[i - 1].state;
    const changed = Object.entries(state).filter(([key, value]) =>
      !Object.hasOwn(prior, key) || JSON.stringify(prior[key]) !== JSON.stringify(value));
    const removed = Object.keys(prior).filter((key) => !Object.hasOwn(state, key));
    return { ...event, changes: Object.fromEntries(changed), removed: removed.length ? removed : undefined };
  });
  return blocks(
    "### Recorded trace",
    trace.violated && `**Violated rule** ${trace.violated}`,
    trace.loop_to ? `The last step loops back to step ${trace.loop_to}.` : "",
    "The first step gives the initial state. Each later step lists changes from the previous step.",
    fence(steps.map((step) => JSON.stringify(step)).join("\n"), "jsonl"),
  );
}

function exhibitMarkdown(item: Exhibit): string {
  const side = item.side === "expected" ? "Expected" : item.side === "actual" ? "Actual" : "";
  const heading = [side, item.title].filter(Boolean).join(" · ") || item.kind;
  let body: string;
  if (item.kind === "table") {
    const { columns, rows } = item;
    const wrongCells = item.wrong?.length ? item.wrong : undefined;
    body = blocks(
      fence(JSON.stringify({ columns, rows, wrongCells }), "json"),
      wrongCells ? "Wrong cells use zero-based [row, column] coordinates." : "",
    );
  } else if (item.kind === "states") {
    body = json({ nodes: item.nodes, edges: item.edges });
  } else {
    body = blocks(fence(item.text, item.language),
      item.marks?.length ? `**Marked lines** ${item.marks.join(", ")}` : "");
  }
  return blocks(`#### ${heading}`, body, item.note);
}

function inputs(cell: Cell): string {
  const { changes } = cell;
  const constants = changes?.constants ?? [];
  const settings = {
    ...(Object.keys(cell.point ?? {}).length && { point: cell.point }),
    ...(changes?.commit && { revisionOverride: changes.commit }),
    ...(constants.length && { constants: cell.role === "control" ? constants
      : Object.fromEntries(constants.map(({ name, after }) => [name, after])) }),
    ...(cell.role === "control" && changes?.settings?.length && { changedSettings: changes.settings }),
    ...(changes?.patch?.length && { appliedEdits: changes.patch }),
    ...(changes?.undone?.length && { omittedEdits: changes.undone }),
  };
  return Object.keys(settings).length ? json(settings) : "";
}

export function runMarkdown(check: Check, cell: Cell, step?: number): string {
  const { outcome, chart } = cell;
  const parts = [
    "## Selected run",
    [
      `- **Run** \`${check.id}/${cell.variant}\` (${cell.role})`,
      cell.title && `- **Title** ${cell.title}`,
      `- **Subject** ${check.subject} (${check.engine})`,
      cell.role === "control" && `- **Expected control verdict** ${cell.expect}`,
      `- **Observed verdict** ${cell.verdict}`,
      step && outcome?.trace?.steps[step - 1] && `- **Selected trace step** ${step}`,
      cell.job_id && `- **Job** \`${cell.job_id}\``,
      check.statement_digest && `- **Statement digest** \`${check.statement_digest}\``,
      cell.required_violation && `- **Required violation** ${cell.required_violation}`,
      cell.control_error && `- **Control error** ${cell.control_error}`,
      cell.refusal && `- **Refusal** ${cell.refusal}`,
    ].filter(Boolean).join("\n"),
  ];
  if (cell.verdict === "conflict") {
    parts.push("Runs disagree. The displayed outcome represents only one run.");
    if (cell.disagreements?.length) {
      parts.push(json(cell.disagreements.map(({ checker, verdict, summary }) => ({ checker, verdict, summary }))));
    }
  }
  const control = cell.role === "control";
  if (control) {
    const mains = check.cells.filter((item) => item.role === "main");
    const baseline = mains.length === 1 && inputs(mains[0]);
    if (baseline) parts.push("### Main run inputs", baseline);
  }
  const settings = inputs(cell);
  if (settings) parts.push(control ? "### Changes from the base check settings" : "### Run inputs", settings);
  if (chart) parts.push(`The chart illustrates ${chart.states} model states and ${chart.moves} moves grouped by ${chart.by.join(", ")}.`);
  if (!outcome) return blocks(...parts, "No current outcome is available.");
  parts.push("### Recorded outcome", [outcome.verdict, outcome.strength].filter(Boolean).join(" · "), outcome.summary);
  if (Object.keys(outcome.stats ?? {}).length) parts.push(json(outcome.stats));
  if (outcome.obligation) parts.push("### Proof obligation", json(outcome.obligation));
  if (outcome.counterexample) parts.push("### Counterexample", json(outcome.counterexample));
  if (outcome.trace?.steps.length) parts.push(traceMarkdown(outcome.trace));
  if (outcome.exhibits?.length) parts.push("### Exhibits", ...outcome.exhibits.map(exhibitMarkdown));
  return blocks(...parts);
}
