import { show } from "./data";
import { Code } from "./parts";
import { StateChart, chartOfExhibit } from "./statechart";
import type { Edit, Excerpt, Exhibit, Source } from "./types";

const SIDE = { expected: "Expected in this check", actual: "Observed in this run", "": "" } as const;

/** Tables, code, and charts of one run. An expected exhibit stands next to the actual one. */
export function Exhibits({ items, holds }: { items: Exhibit[]; holds?: boolean }) {
  const rows: Exhibit[][] = [];
  for (const item of items) {
    const open = rows.find((row) => row.length === 1 && row[0].side && item.side && row[0].side !== item.side);
    if (open) open.push(item); else rows.push([item]);
  }
  return <>{rows.map((row, i) => (
    <div key={i} className={row.length > 1 ? "pair" : ""}>
      {[...row].sort((a, b) => (a.side === "expected" ? -1 : 1) - (b.side === "expected" ? -1 : 1)).map((item, j) => (
        <figure key={j} className={`exhibit ${item.side}`}>
          <figcaption>{item.side && <b>{holds && item.side === "actual" ? "✓ " : ""}{SIDE[item.side]}</b>} {item.title}</figcaption>
          <One item={item} />
          {item.note && <p className="faint">{item.note}</p>}
        </figure>
      ))}
    </div>
  ))}</>;
}

function One({ item }: { item: Exhibit }) {
  if (item.kind === "states") {
    const [nodes, edges] = chartOfExhibit(item);
    return <StateChart nodes={nodes} edges={edges} />;
  }
  if (item.kind === "table") {
    const wrong = new Set(item.wrong.map(([row, column]) => `${row}.${column}`));
    return (
      <div className="scroll"><table className="cells data">
        {item.columns.length > 0 && <thead><tr>{item.columns.map((name) => <th key={name}>{name}</th>)}</tr></thead>}
        <tbody>{item.rows.slice(0, 60).map((row, i) => (
          <tr key={i}>{row.map((value, j) => (
            <td key={j} className={wrong.has(`${i}.${j}`) ? "wrong" : ""}>{value === null ? <span className="null">NULL</span> : show(value)}{wrong.has(`${i}.${j}`) && <span className="mark critical"> ✕</span>}</td>
          ))}</tr>
        ))}{item.rows.length === 0 && <tr><td className="faint" colSpan={Math.max(1, item.columns.length)}>no rows</td></tr>}</tbody>
      </table>{item.rows.length > 60 && <p>Showing the first 60 of {item.rows.length} rows.</p>}</div>
    );
  }
  if (item.kind === "code" && item.marks.length) return <Lines text={item.text} first={1} marks={new Set(item.marks)} />;
  if (item.kind === "code") return <Code path={`x.${item.language || "txt"}`} text={item.text} />;
  return <p className="told">{item.text}</p>;
}

function Lines({ text, first, marks }: { text: string; first: number; marks: Set<number> }) {
  return (
    <pre className="code lines"><code>{text.split("\n").map((row, i) => (
      <span key={i} className={marks.has(first + i) ? "hot" : ""}><i>{first + i}</i>{row || " "}</span>
    ))}</code></pre>
  );
}

/** Lines of the pinned source, with the lines that the claim names. */
export function SourceLines({ item, source, link }: { item: Excerpt; source: Source; link: string | null }) {
  const marks = new Set(Array.from({ length: item.marks[1] - item.marks[0] + 1 }, (_, i) => item.marks[0] + i));
  return (
    <figure className="exhibit">
      <figcaption>{link ? <a href={link} target="_blank" rel="noreferrer">{item.file}:{item.lines}</a> : <code>{item.file}:{item.lines}</code>} <span className="faint">at {source.commit.slice(0, 10)}</span></figcaption>
      <Lines text={item.text} first={item.first} marks={marks} />
    </figure>
  );
}

/** A control as a change of the real source. */
export function Diff({ edits }: { edits: Edit[] }) {
  return <>{edits.map((edit, i) => {
    const before = edit.find.split("\n"), after = edit.replace.split("\n");
    let head = 0, tail = 0;
    while (head < before.length && head < after.length && before[head] === after[head]) head++;
    while (tail < before.length - head && tail < after.length - head && before[before.length - 1 - tail] === after[after.length - 1 - tail]) tail++;
    const rows: [string, string][] = [
      ...before.slice(0, head).map((row): [string, string] => [" ", row]),
      ...before.slice(head, before.length - tail).map((row): [string, string] => ["−", row]),
      ...after.slice(head, after.length - tail).map((row): [string, string] => ["+", row]),
      ...before.slice(before.length - tail).map((row): [string, string] => [" ", row]),
    ];
    return (
      <figure key={i} className="exhibit">
        <figcaption><code>{edit.file}</code></figcaption>
        <pre className="code diff"><code>{rows.map(([sign, row], j) => (
          <span key={j} className={sign === "+" ? "plus" : sign === "−" ? "minus" : ""}><i>{sign}</i>{row || " "}</span>
        ))}</code></pre>
      </figure>
    );
  })}</>;
}
