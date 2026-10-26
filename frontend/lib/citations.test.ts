import { describe, expect, it } from "vitest";

import type { Source } from "./api";
import { citedNumbers, visibleSources } from "./citations";

function source(n: number): Source {
  return { n, doc_name: "a.pdf", page: n, text: `passage ${n}` };
}

describe("citedNumbers", () => {
  it("reads ascii brackets", () => {
    expect(citedNumbers("A claim [1] and another [3].")).toEqual(new Set([1, 3]));
  });

  it("reads full-width brackets", () => {
    expect(citedNumbers("A claim 【2】.")).toEqual(new Set([2]));
  });

  it("reads mixed text", () => {
    expect(citedNumbers("One [1], two 【2】, one again [1].")).toEqual(new Set([1, 2]));
  });

  it("returns an empty set when nothing is cited", () => {
    expect(citedNumbers("No citations here.").size).toBe(0);
  });
});

describe("visibleSources", () => {
  const all = [source(1), source(2), source(3)];

  it("returns only the cited sources", () => {
    expect(visibleSources(all, "See [1] and 【3】.").map((s) => s.n)).toEqual([1, 3]);
  });

  it("returns all sources when the answer cites none", () => {
    expect(visibleSources(all, "No citations here.")).toEqual(all);
  });
});
