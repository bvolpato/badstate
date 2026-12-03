import { useEffect, useRef, useState } from "react";

export function CopyMarkdown({ getMarkdown }: { getMarkdown: () => string }) {
  const [status, setStatus] = useState<"idle" | "copying" | "copied" | "error">("idle");
  const [manual, setManual] = useState("");
  const button = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (status !== "copied") return;
    const timer = setTimeout(() => setStatus("idle"), 2500);
    return () => clearTimeout(timer);
  }, [status]);

  async function copy() {
    if (status === "copying") return;
    setManual("");
    setStatus("copying");
    let markdown = "";
    try {
      markdown = getMarkdown();
      await navigator.clipboard.writeText(markdown);
      setStatus("copied");
    } catch {
      setStatus(markdown ? "idle" : "error");
      setManual(markdown);
    }
  }

  return <>
    <span className="copy-markdown">
      <button type="button" ref={button} onClick={copy} aria-disabled={status === "copying"}
        title="Copy the claim, all check summaries, the selected run and available source excerpts.">
        Copy as Markdown
      </button>
      <span role="status">
        {status === "copied" ? "Copied" : status === "error" ? "Could not prepare Markdown." : ""}
      </span>
    </span>
    {manual && <div className="copy-manual">
      <label>Clipboard unavailable. Copy the selected Markdown manually.
        <textarea readOnly autoFocus onFocus={(event) => event.currentTarget.select()} rows={6} value={manual} />
      </label>
      <button type="button" onClick={() => { setManual(""); button.current?.focus(); }}>Close</button>
    </div>}
  </>;
}
