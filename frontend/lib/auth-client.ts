import { createAuthClient } from "better-auth/react";
import { anonymousClient, jwtClient } from "better-auth/client/plugins";
import { createTokenCache } from "./token";

// Talks to the Better Auth route handler on this same origin (/api/auth).
export const authClient = createAuthClient({
  plugins: [anonymousClient(), jwtClient()],
});

// Short-lived JWTs for the FastAPI backend, minted from the session cookie.
export const tokenCache = createTokenCache(async () => {
  const { data, error } = await authClient.token();
  if (error || !data?.token) throw new Error("Could not start a session. Refresh the page to try again.");
  return data.token;
});
