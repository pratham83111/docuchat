import { describe, expect, it, vi } from "vitest";
import { createTokenCache } from "./token";

// An unsigned token shaped like a JWT: only the exp claim matters to the cache.
function fakeToken(exp: number, label = "t"): string {
  const encode = (value: object) => Buffer.from(JSON.stringify(value)).toString("base64url");
  return `${encode({ alg: "none" })}.${encode({ sub: label, exp })}.sig`;
}

describe("createTokenCache", () => {
  it("reuses a token until 60 seconds before it expires", async () => {
    let nowMs = 1_000_000_000;
    const first = fakeToken(nowMs / 1000 + 900, "first");
    const fetchToken = vi.fn().mockResolvedValueOnce(first).mockResolvedValue(fakeToken(0, "other"));
    const cache = createTokenCache(fetchToken, () => nowMs);

    expect(await cache.get()).toBe(first);
    nowMs += 839_000; // 61 seconds left
    expect(await cache.get()).toBe(first);
    expect(fetchToken).toHaveBeenCalledTimes(1);
  });

  it("fetches a new token when the cached one is about to expire", async () => {
    let nowMs = 1_000_000_000;
    const first = fakeToken(nowMs / 1000 + 900, "first");
    const second = fakeToken(nowMs / 1000 + 1800, "second");
    const fetchToken = vi.fn().mockResolvedValueOnce(first).mockResolvedValueOnce(second);
    const cache = createTokenCache(fetchToken, () => nowMs);

    expect(await cache.get()).toBe(first);
    nowMs += 841_000; // 59 seconds left
    expect(await cache.get()).toBe(second);
    expect(fetchToken).toHaveBeenCalledTimes(2);
  });

  it("clear forces a new token", async () => {
    const nowMs = 1_000_000_000;
    const first = fakeToken(nowMs / 1000 + 900, "first");
    const second = fakeToken(nowMs / 1000 + 900, "second");
    const fetchToken = vi.fn().mockResolvedValueOnce(first).mockResolvedValueOnce(second);
    const cache = createTokenCache(fetchToken, () => nowMs);

    expect(await cache.get()).toBe(first);
    cache.clear();
    expect(await cache.get()).toBe(second);
    expect(fetchToken).toHaveBeenCalledTimes(2);
  });
});
