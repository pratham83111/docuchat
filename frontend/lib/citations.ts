import type { Source } from "./api";

// Models occasionally emit full-width brackets (【1】) instead of [1], markdown bold, and
// narrow no-break spaces that render as cramped gaps in the serif face.
export const CITATION_RE = /[[【](\d+)[\]】]/g;

export function citedNumbers(text: string): Set<number> {
  return new Set([...text.matchAll(CITATION_RE)].map((m) => Number(m[1])));
}

export function visibleSources(sources: Source[], text: string): Source[] {
  return sources.filter((s) => {
    // list only what the answer cites; fall back to all if it cites nothing
    const cited = citedNumbers(text);
    return cited.size === 0 || cited.has(s.n);
  });
}
