// Server only: holds the database connection and the auth secret. Import it from route
// handlers and server code, never from a client component.
import { betterAuth } from "better-auth";
import { nextCookies } from "better-auth/next-js";
import { anonymous, jwt } from "better-auth/plugins";
import { Pool } from "pg";

const pool = new Pool({ connectionString: process.env.DATABASE_URL });

const googleClientId = process.env.GOOGLE_CLIENT_ID;
const googleClientSecret = process.env.GOOGLE_CLIENT_SECRET;

export const auth = betterAuth({
  database: pool,
  baseURL: process.env.BETTER_AUTH_URL,
  socialProviders:
    googleClientId && googleClientSecret
      ? { google: { clientId: googleClientId, clientSecret: googleClientSecret } }
      : {},
  plugins: [
    anonymous({
      // A guest who signs in keeps what they uploaded and asked; the guest user is deleted after.
      onLinkAccount: async ({ anonymousUser, newUser }) => {
        const from = anonymousUser.user.id;
        const to = newUser.user.id;
        if (from === to) return;
        await pool.query("SELECT transfer_guest_data($1, $2)", [from, to]);
      },
    }),
    jwt({
      jwt: {
        expirationTime: "15m",
        definePayload: ({ user }) => ({ is_anonymous: Boolean(user.isAnonymous) }),
      },
    }),
    nextCookies(),
  ],
});
