// The data contract of `src/badstate/snapshot.py`.

export type Verdict =
  | "holds" | "refuted" | "inconclusive" | "not-run" | "conflict" | "vacuous"
  | "unproven-control" | "partial" | "open" | "dead";

export interface Evidence {
  check: string; engine: string; subject: string; verdict: Verdict; strength: string | null;
  confirmations: number; controls: string; review: string; cases?: number;
}
export type Severity = "" | "critical" | "high" | "medium" | "low";
export interface Assessment {
  kind: "bug" | "conditional" | "expected" | "unresolved" | "supported";
  reason: string; stale: boolean;
}
/** The steps of a counterexample as numbers of lanes, for a small picture. */
export interface Shape { lanes: number; steps: number[]; bad: boolean }
export interface ClaimSummary {
  ref: string; id: string; title: string; statement: string; kind: string; origin: string;
  depends_on: string[]; verdict: Verdict; finding: boolean; surprise: boolean; dead: string;
  evidence: Evidence[]; headline?: string; severity?: Severity; impact?: string; shape?: Shape | null;
  assessment?: Assessment | null; gaps?: string[];
}
export interface Anchor { file: string; lines: string }
export interface Source { type: string; repo: string; commit: string; path: string }
export interface Atlas {
  components: { id: string; title: string; kind: string; summary: string; source: Anchor | null }[];
  edges: { from: string; to: string; label: string }[];
  state: { id: string; owner: string; title: string; durable: boolean }[];
  actions: { id: string; component: string; title: string; atomic: boolean; source: Anchor | null }[];
  faults: string[];
}
export interface LabPoint {
  point: Record<string, string>; verdicts: Record<string, Verdict>; predicted: Verdict;
}
export interface Lab {
  system: string; title: string; summary: string; axes: Record<string, string[]>;
  checks: string[]; points: LabPoint[];
}
export interface System {
  slug: string; title: string; kind: string; summary: string; question?: string; source: Source; atlas: Atlas;
  claims: ClaimSummary[]; labs: Lab[]; parked?: number;
}
export interface RunAttempt {
  id: string; job: string; ref: string; check: string; variant: string; engine: string; host: string; platform: string;
  started: number; wall_ms: number; verdict: Verdict; role: string;
}
export interface Run {
  run_id: string; started: number; ended: number; hosts: string[]; attempts: RunAttempt[];
}
export interface Note { at: number; ref: string; action: string; text: string }
export interface Win {
  id: string; title: string; headline: string; kind: string; rank: string; date: string; claims: string[];
  impact: string; lesson: string; limits: string; state: string; digest: string;
  disclosure: { status: string; affects: string; note: string };
  novelty: { status: string; note: string; sources: string[] };
  gates: { name: string; passed: boolean; detail: string }[]; verdicts: Record<string, Verdict>;
  page?: string; scope_note?: string;
}
export interface Index {
  version: string; generated: number; live: boolean; systems: System[];
  next: { urgency: number; ref: string; text: string }[]; runs: Run[]; notes: Note[]; wins: Win[];
}

export interface TraceStep {
  index: number; action: string; actor: string; text: string;
  state: Record<string, unknown>; changed: string[]; source?: number;
}
export interface Trace { steps: TraceStep[]; actors: string[]; violated: string; loop_to?: number }
export interface ObligationResult {
  id: string; statement: string; proved: boolean; uses: string[]; type: string; axioms: string[];
  control: boolean; file: string; error: string;
}
export interface Exhibit {
  kind: "table" | "code" | "states" | "text"; title: string; side: "" | "expected" | "actual"; note: string;
  columns: string[]; rows: unknown[][]; wrong: number[][]; language: string; text: string; marks: number[];
  nodes: { id: string; title: string; note: string; tone: string }[];
  edges: { from: string; to: string; label: string; tone: string }[];
}
export interface ChartData {
  by: string[]; title: string; states: number; moves: number;
  nodes: { id: string; values: Record<string, string>; states: number; start: boolean; bad?: boolean; steps?: number[] }[];
  edges: { from: string; to: string; actions: Record<string, number>; steps?: number[] }[];
}
export interface Edit { file: string; find: string; replace: string }
export interface Changes {
  constants?: { name: string; before: unknown; after: unknown }[]; patch?: Edit[]; undone?: Edit[]; commit?: string;
  settings?: string[];
}
export interface Excerpt { file: string; lines: string; first: number; marks: [number, number]; text: string }
export interface Outcome {
  verdict: Verdict; strength?: string; summary: string; stats: Record<string, unknown>;
  trace?: Trace; counterexample?: Record<string, unknown>; exhibits?: Exhibit[]; obligation?: ObligationResult; detail: string;
}
export interface Cell {
  disagreements?: {host: string; checker: string; verdict: Verdict; summary: string}[];
  required_violation?: string; control_error?: string;
  variant: string; role: "main" | "control" | "obligation"; title: string; expect: Verdict;
  point: Record<string, string>; verdict: Verdict; hosts: string[]; stale: number; refusal: string;
  job_id: string; outcome: Outcome | null; changes?: Changes; chart?: ChartData | null;
  attempts: {
    attempt_id: string; run_id: string; host: string; platform: string; sandbox: string;
    wall_ms: number; started: number; verdict: Verdict; tools: Record<string, string>;
  }[];
}
export interface Check {
  id: string; title: string; engine: string; subject: string; expect: Verdict; verdict: Verdict;
  expected: boolean; strength: string | null; confirmations: number; controls: string;
  bounds: string; assumptions: string[]; validated_by: string; review_stale: boolean;
  review: { reader: string; author: string; verdict: string; notes: string } | null;
  statement_digest: string; chart?: { by: string[]; title: string } | null;
  files: { path: string; role: string; text: string }[];
  cells: Cell[];
  obligations: { id: string; statement: string; uses?: string[]; file: string; control?: boolean }[];
}
export interface Sentence { text: string; refs: string[] }
export interface ClaimDetail extends ClaimSummary {
  system: { slug: string; title: string; source: Source };
  why: string; anchors: Anchor[]; excerpts?: Excerpt[]; checks: Check[];
  explanation: {
    author: string; summary: Sentence[]; next: Sentence[]; headline?: string; severity?: Severity; impact?: string;
    story?: Sentence[]; fix?: Sentence[]; limits?: Sentence[];
  } | null;
}
