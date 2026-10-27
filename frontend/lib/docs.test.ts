import { describe, expect, it } from "vitest";

import type { Doc } from "./api";
import { isReady, isRemovable, mergeDocs, needsPolling, nextSelection, restoreSelection, withoutDoc } from "./docs";

function doc(status: Doc["status"]): Doc {
  return { id: status, name: `${status}.pdf`, is_sample: false, status, error: null };
}

describe("isReady", () => {
  it("is true only for ready", () => {
    expect(isReady(doc("ready"))).toBe(true);
    expect(isReady(doc("queued"))).toBe(false);
    expect(isReady(doc("processing"))).toBe(false);
    expect(isReady(doc("failed"))).toBe(false);
  });
});

describe("needsPolling", () => {
  it("is true while any document is queued or processing", () => {
    expect(needsPolling([doc("ready"), doc("queued")])).toBe(true);
    expect(needsPolling([doc("processing")])).toBe(true);
  });

  it("is false when every document is ready or failed, and for an empty list", () => {
    expect(needsPolling([doc("ready"), doc("failed")])).toBe(false);
    expect(needsPolling([])).toBe(false);
  });
});

function named(id: string, status: Doc["status"]): Doc {
  return { id, name: `${id}.pdf`, is_sample: false, status, error: null };
}

describe("mergeDocs", () => {
  it("keeps a held doc that the server list does not have yet", () => {
    const prev = [named("a", "ready"), named("b", "queued")];
    const merged = mergeDocs(prev, [named("a", "ready")], new Set(["b"]));
    expect(merged.map((d) => d.id)).toEqual(["a", "b"]);
  });

  it("uses the server version once it has the held doc", () => {
    const prev = [named("b", "queued")];
    const merged = mergeDocs(prev, [named("b", "processing")], new Set(["b"]));
    expect(merged).toEqual([named("b", "processing")]);
  });

  it("drops non-held local docs the server no longer has", () => {
    const merged = mergeDocs([named("a", "ready"), named("c", "ready")], [named("a", "ready")], new Set());
    expect(merged.map((d) => d.id)).toEqual(["a"]);
  });
});

describe("nextSelection", () => {
  it("selects a doc the first time it turns ready, then lets a deselect stick", () => {
    let awaiting = new Set<string>();
    let r = nextSelection([], [named("b", "queued")], awaiting);
    expect(r.selected).toEqual([]);
    r = nextSelection(r.selected, [named("b", "ready")], r.awaiting);
    expect(r.selected).toEqual(["b"]);
    r = nextSelection([], [named("b", "ready")], r.awaiting);
    expect(r.selected).toEqual([]);
    awaiting = r.awaiting;
    expect(awaiting.has("b")).toBe(false);
  });

  it("does not auto-select docs that were already ready", () => {
    const r = nextSelection([], [named("a", "ready")], new Set());
    expect(r.selected).toEqual([]);
  });

  it("never keeps or adds a failed doc", () => {
    const r = nextSelection(["b"], [named("b", "failed")], new Set(["b"]));
    expect(r.selected).toEqual([]);
  });
});

describe("isRemovable", () => {
  it("is false for samples, queued and processing documents", () => {
    expect(isRemovable({ ...doc("ready"), is_sample: true })).toBe(false);
    expect(isRemovable(doc("queued"))).toBe(false);
    expect(isRemovable(doc("processing"))).toBe(false);
  });

  it("is true for ready and failed documents that are not samples", () => {
    expect(isRemovable(doc("ready"))).toBe(true);
    expect(isRemovable(doc("failed"))).toBe(true);
  });
});

describe("withoutDoc", () => {
  it("removes by id and keeps the order of the rest", () => {
    const list = [named("a", "ready"), named("b", "ready"), named("c", "failed")];
    expect(withoutDoc(list, "b").map((d) => d.id)).toEqual(["a", "c"]);
  });
});

describe("restoreSelection", () => {
  it("keeps only existing ready documents in order", () => {
    const list = [named("a", "ready"), named("b", "processing"), named("c", "ready"), named("d", "failed")];
    expect(restoreSelection(list, ["c", "gone", "b", "a", "d"])).toEqual(["c", "a"]);
  });
});
