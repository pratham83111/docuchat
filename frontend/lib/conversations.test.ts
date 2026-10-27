import { describe, expect, it } from "vitest";

import type { ConversationSummary } from "./api";
import { newestFirst } from "./conversations";

function chat(id: string, updated_at: string): ConversationSummary {
  return { id, title: id, updated_at, doc_ids: [] };
}

describe("newestFirst", () => {
  it("orders by the parsed date, newest first, without changing the input", () => {
    const list = [
      chat("a", "2026-10-27T10:00:00+00:00"),
      chat("b", "2026-10-27T09:00:00-05:00"),
      chat("c", "2026-10-26T23:00:00Z"),
    ];
    expect(newestFirst(list).map((c) => c.id)).toEqual(["b", "a", "c"]);
    expect(list.map((c) => c.id)).toEqual(["a", "b", "c"]);
  });
});
