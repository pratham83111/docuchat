import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const tokenCache = vi.hoisted(() => ({ get: vi.fn<() => Promise<string>>(), clear: vi.fn() }));
vi.mock("./auth-client", () => ({ tokenCache }));

import { apiFetch, deleteDoc, listDocs, streamChat } from "./api";

const fetchMock = vi.fn<typeof fetch>();

function authHeader(call: number): string | null {
  const init = fetchMock.mock.calls[call][1];
  return new Headers(init?.headers).get("Authorization");
}

beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  fetchMock.mockReset();
  tokenCache.get.mockReset();
  tokenCache.clear.mockReset();
});

describe("apiFetch", () => {
  it("sends the bearer token", async () => {
    tokenCache.get.mockResolvedValue("token-1");
    fetchMock.mockResolvedValue(new Response("[]", { status: 200 }));

    const res = await apiFetch("/docs-list");

    expect(res.status).toBe(200);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][0]).toMatch(/\/docs-list$/);
    expect(authHeader(0)).toBe("Bearer token-1");
  });

  it("retries once with a fresh token after a 401", async () => {
    tokenCache.get.mockResolvedValueOnce("stale").mockResolvedValueOnce("fresh");
    fetchMock
      .mockResolvedValueOnce(new Response(null, { status: 401 }))
      .mockResolvedValueOnce(new Response("[]", { status: 200 }));

    const res = await apiFetch("/docs-list", { headers: { "Content-Type": "application/json" } });

    expect(res.status).toBe(200);
    expect(tokenCache.clear).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(authHeader(0)).toBe("Bearer stale");
    expect(authHeader(1)).toBe("Bearer fresh");
    expect(new Headers(fetchMock.mock.calls[1][1]?.headers).get("Content-Type")).toBe(
      "application/json",
    );
  });

  it("does not retry a second time", async () => {
    tokenCache.get.mockResolvedValue("token");
    fetchMock.mockImplementation(async () => new Response(null, { status: 401 }));

    const res = await apiFetch("/docs-list");

    expect(res.status).toBe(401);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});

describe("error messages", () => {
  it("shows the quota sentence from a 429 body", async () => {
    tokenCache.get.mockResolvedValue("token");
    const body = { detail: "You have reached the limit of 3 documents.", code: "quota_documents", limit: 3 };
    fetchMock.mockResolvedValue(Response.json(body, { status: 429 }));

    await expect(listDocs()).rejects.toThrow("You have reached the limit of 3 documents.");
  });

  it("falls back to the generic sentence for a 429 without a detail", async () => {
    tokenCache.get.mockResolvedValue("token");
    fetchMock.mockResolvedValue(Response.json({ error: "Rate limit exceeded: 10 per 1 minute" }, { status: 429 }));

    await expect(listDocs()).rejects.toThrow("Rate limit reached. Please try again later.");
  });
});

describe("deleteDoc", () => {
  it("sends DELETE to the encoded id", async () => {
    tokenCache.get.mockResolvedValue("token");
    fetchMock.mockResolvedValue(new Response(null, { status: 204 }));

    await deleteDoc("a/b c");

    expect(fetchMock.mock.calls[0][0]).toMatch(/\/documents\/a%2Fb%20c$/);
    expect(fetchMock.mock.calls[0][1]?.method).toBe("DELETE");
  });

  it("treats a 404 as already removed", async () => {
    tokenCache.get.mockResolvedValue("token");
    fetchMock.mockResolvedValue(Response.json({ detail: "Document not found" }, { status: 404 }));

    await expect(deleteDoc("x")).resolves.toBeUndefined();
  });

  it("still throws on 403", async () => {
    tokenCache.get.mockResolvedValue("token");
    const detail = "Sample documents cannot be removed.";
    fetchMock.mockResolvedValue(Response.json({ detail }, { status: 403 }));

    await expect(deleteDoc("x")).rejects.toThrow(detail);
  });

  it("throws the backend detail on 409", async () => {
    tokenCache.get.mockResolvedValue("token");
    const detail = "This document is still processing.";
    fetchMock.mockResolvedValue(Response.json({ detail }, { status: 409 }));

    await expect(deleteDoc("x")).rejects.toThrow(detail);
  });
});

function sse(...events: [string, unknown][]): Response {
  const text = events.map(([name, data]) => `event: ${name}\n` + `data: ${JSON.stringify(data)}\n\n`).join("");
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(new TextEncoder().encode(text));
      controller.close();
    },
  });
  return new Response(body, { status: 200 });
}

function handlers() {
  return { onSources: vi.fn(), onModel: vi.fn(), onToken: vi.fn() };
}

describe("streamChat", () => {
  it("calls onModel with the model event", async () => {
    tokenCache.get.mockResolvedValue("token");
    fetchMock.mockResolvedValue(
      sse(["sources", []], ["model", { name: "backup-1", fallback: true }], ["token", "Hi"], ["done", {}]),
    );
    const h = handlers();

    await streamChat("q", ["d"], h);

    expect(h.onModel).toHaveBeenCalledWith({ name: "backup-1", fallback: true });
    expect(h.onToken).toHaveBeenCalledWith("Hi");
  });

  it("throws when the stream sends an error event", async () => {
    tokenCache.get.mockResolvedValue("token");
    const msg = "The answer stopped unexpectedly. Please try again.";
    fetchMock.mockResolvedValue(sse(["token", "Hi"], ["error", msg], ["done", {}]));
    const h = handlers();

    await expect(streamChat("q", ["d"], h)).rejects.toThrow(msg);
    expect(h.onToken).toHaveBeenCalledWith("Hi");
  });
});
