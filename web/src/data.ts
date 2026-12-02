import { useEffect, useState } from "react";
import type { ClaimDetail, Index, Source } from "./types";

// A report is one file, and it has its data inside.
export const HELD = typeof window === "undefined" ? undefined
  : (window as unknown as { __BADSTATE__?: Record<string, unknown> }).__BADSTATE__;

async function load<T>(path: string): Promise<T> {
  if (HELD) {
    if (!(path in HELD)) throw new Error(`${path}: not in this file`);
    return HELD[path] as T;
  }
  const response = await fetch(path, { cache: "no-store" });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(typeof body?.error === "string" && body.error.trim() ? body.error : `${path}: ${response.status}`);
  }
  return response.json();
}

function useLoad<T>(path: string | null, key: number): { data: T | null; error: string } {
  const [state, setState] = useState<{ data: T | null; error: string; path: string | null }>({
    data: null, error: "", path: null,
  });
  useEffect(() => {
    if (!path) return;
    let current = true;
    load<T>(path).then(
      (data) => current && setState({ data, error: "", path }),
      (error) => current && setState({ data: null, error: String(error), path }),
    );
    return () => { current = false; };
  }, [path, key]);
  // Do not show the data of another page while this page loads.
  return state.path === path ? state : { data: null, error: "" };
}

export const useIndex = (key: number) => useLoad<Index>("data/index.json", key);
export const useClaim = (ref: string, key: number) =>
  useLoad<ClaimDetail>(`data/claims/${ref}.json`, key);

export async function steer(ref: string, action: string, text: string): Promise<void> {
  const response = await fetch("api/steer", {
    method: "POST",
    headers: { "content-type": "application/json", "x-badstate": "1" },
    body: JSON.stringify({ ref, action, text }),
  });
  if (!response.ok) throw new Error((await response.json()).error);
}

export function useRoute(): string[] {
  const read = () => window.location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const update = () => { setRoute(read()); window.scrollTo(0, 0); };
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, []);
  return route;
}

export function sourceLink(source: Source, file: string, lines: string): string | null {
  if (source.type !== "git") return null;
  const [first, last] = lines.split("-");
  const anchor = first ? `#L${first}${last ? `-L${last}` : ""}` : "";
  return `${source.repo}/blob/${source.commit}/${file}${anchor}`;
}

export const seconds = (ms: number) =>
  ms < 950 ? `${Math.round(ms)} ms` : ms < 60_000 ? `${(ms / 1000).toFixed(1)} s` : `${(ms / 60_000).toFixed(1)} min`;
export const when = (at: number) =>
  new Date(at * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

/** Show a value of a state as short text. */
export function show(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(show).join(", ")}]`;
  if (value && typeof value === "object") {
    return `{${Object.entries(value).map(([key, item]) => `${key}: ${show(item)}`).join(", ")}}`;
  }
  if (value === true) return "true";
  if (value === false) return "false";
  return String(value);
}
