import { useState, type ReactNode } from "react";
import type { Verdict, Win } from "./types";

const LOOK: Record<string, { tone: string; icon: string; label: string }> = {
  holds: { tone: "good", icon: "✓", label: "holds" },
  refuted: { tone: "critical", icon: "✕", label: "refuted" },
  partial: { tone: "warning", icon: "◐", label: "partly checked" },
  inconclusive: { tone: "warning", icon: "?", label: "inconclusive" },
  vacuous: { tone: "serious", icon: "!", label: "vacuous" },
  conflict: { tone: "serious", icon: "!", label: "runs disagree" },
  "unproven-control": { tone: "warning", icon: "◐", label: "control missing" },
  "not-run": { tone: "muted", icon: "○", label: "not run" },
  open: { tone: "muted", icon: "○", label: "open" },
  dead: { tone: "muted", icon: "†", label: "dead" },
};
export const look = (verdict: Verdict | string) =>
  LOOK[verdict] ?? { tone: "muted", icon: "○", label: verdict };

export function Badge({ verdict, label }: { verdict: Verdict | string; label?: string }) {
  const { tone, icon, label: usual } = look(verdict);
  return (
    <span className={`badge ${tone}`}>
      <span className="icon" aria-hidden>{icon}</span>{label ?? usual}
    </span>
  );
}

export function Mark({ verdict }: { verdict: Verdict | string }) {
  const { tone, icon, label } = look(verdict);
  return <span className={`mark ${tone}`} title={label} aria-label={label}>{icon}</span>;
}

const ADDRESS = /(https?:\/\/[^\s<>"]*[^\s<>".,;:)])/;

/** Text with `code` between backticks, and addresses as links. */
export function Prose({ text }: { text: string }) {
  return <>{text.split("`").map((part, i) => (i % 2 ? <code key={i}>{part}</code>
    : part.split(ADDRESS).map((piece, j) => (j % 2 ? <a key={j} href={piece} target="_blank" rel="noreferrer">{piece.replace(/^https?:\/\/(www\.|github\.com\/)?/, "")}</a> : piece))))}</>;
}

export function ScopeCorrection({ win }: { win: Win }) {
  return win.scope_note ? <aside className="correction">
    <b>Later correction to the published result · {win.id}</b>
    <p><Prose text={win.scope_note} /></p>
  </aside> : null;
}

const KEYWORDS: Record<string, RegExp> = {
  lean: /\b(theorem|lemma|def|abbrev|structure|inductive|namespace|end|import|by|intro|have|exact|where|match|with|if|then|else|fun|induction|cases|case|simp|omega|rw|refine|obtain|termination_by|decreasing_by|open|only|at|show|constructor|Prop|Nat|Int|List|Bool)\b/g,
  tla: /\b(MODULE|EXTENDS|CONSTANTS?|VARIABLES?|LET|IN|IF|THEN|ELSE|CASE|OTHER|UNCHANGED|EXCEPT|DOMAIN|CHOOSE|TRUE|FALSE|SUBSET|WF_vars)\b/g,
  rs: /\b(fn|let|mut|pub|struct|impl|use|if|else|match|for|while|loop|return|self|Self|unsafe|mod|move|as|true|false|Some|None)\b/g,
  py: /\b(def|return|import|from|for|in|if|else|elif|while|with|as|not|and|or|True|False|None|lambda|class|try|except)\b/g,
  yaml: /^[ -]*[\w.-]+(?=:)/gm,
  sh: /^\$ [^\n]*|^(uv|git|pnpm)\b/gm,
  json: /"[\w ]+"(?=:)/g,
  smt2: /\b(declare-const|define-const|assert|ite|not|and|check-sat|bvadd|bvsub|bvsdiv|bvsle|bvslt)\b/g,
};
const COMMENT: Record<string, RegExp> = {
  lean: /(\/-[\s\S]*?-\/|--[^\n]*)/g,
  tla: /(\(\*[\s\S]*?\*\)|\\\*[^\n]*)/g,
  rs: /(\/\/[^\n]*)/g,
  py: /("""[\s\S]*?"""|#[^\n]*)/g,
  smt2: /(;[^\n]*)/g,
  yaml: /(^\s*#[^\n]*)/gm,
  sh: /(\s#[^\n]*)/g,
  json: /(\u0000)/g,
};

function highlight(text: string, language: string): ReactNode[] {
  const comment = COMMENT[language], keyword = KEYWORDS[language];
  if (!comment || !keyword) return [text];
  return text.split(comment).map((part, i) => {
    if (i % 2) return <i key={i} className="comment">{part}</i>;
    const pieces: ReactNode[] = [];
    let last = 0;
    for (const match of part.matchAll(keyword)) {
      pieces.push(part.slice(last, match.index), <b key={match.index}>{match[0]}</b>);
      last = match.index! + match[0].length;
    }
    pieces.push(part.slice(last));
    return <span key={i}>{pieces}</span>;
  });
}

export function Code({ path, text }: { path: string; text: string }) {
  return <pre className="code"><code>{highlight(text, path.split(".").pop() ?? "")}</code></pre>;
}

export function Files({ files, open, onOpen }: {
  files: { path: string; role: string; text: string }[];
  open?: string; onOpen?: (path: string) => void;
}) {
  const [own, setOwn] = useState("");
  const chosen = open ?? own;
  const choose = (path: string) => (onOpen ?? setOwn)(path === chosen ? "" : path);
  const file = files.find((item) => item.path === chosen);
  return (
    <div className="files">
      <div className="tabs">
        {files.map((item) => (
          <button key={item.path} className={item.path === chosen ? "on" : ""} onClick={() => choose(item.path)}
            title={item.role === "statement" ? "Says what is checked. Read this first." : "Proof or program"}>
            {item.role === "statement" ? "§ " : ""}{item.path.split("/").pop()}
          </button>
        ))}
      </div>
      {file && <Code path={file.path} text={file.text} />}
    </div>
  );
}
