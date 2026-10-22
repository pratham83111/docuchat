// Refresh this long before the exp claim so a token never expires on its way to the API.
const REFRESH_MARGIN_SECONDS = 60;

// Reads the exp claim without verifying the signature; the API does the verifying.
function expiresAt(token: string): number {
  try {
    const payload = token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
    const exp = JSON.parse(atob(payload.padEnd(Math.ceil(payload.length / 4) * 4, "="))).exp;
    return typeof exp === "number" ? exp : 0;
  } catch {
    return 0;
  }
}

export function createTokenCache(
  fetchToken: () => Promise<string>,
  now: () => number = Date.now,
): { get(): Promise<string>; clear(): void } {
  let cached: { token: string; exp: number } | null = null;
  let pending: Promise<string> | null = null;
  // Bumped by clear() so a request already in flight cannot refill the cache afterwards.
  let generation = 0;

  return {
    get() {
      if (cached && now() / 1000 < cached.exp - REFRESH_MARGIN_SECONDS) {
        return Promise.resolve(cached.token);
      }
      if (pending) return pending;
      const started = generation;
      const request = fetchToken()
        .then((token) => {
          if (started === generation) cached = { token, exp: expiresAt(token) };
          return token;
        })
        .finally(() => {
          if (pending === request) pending = null;
        });
      pending = request;
      return request;
    },
    clear() {
      generation += 1;
      cached = null;
      pending = null;
    },
  };
}
