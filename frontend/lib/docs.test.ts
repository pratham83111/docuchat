import { describe, expect, it } from "vitest";

import type { Doc } from "./api";
import { isReady, needsPolling } from "./docs";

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
