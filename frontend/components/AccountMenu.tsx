"use client";

import { authClient, tokenCache } from "@/lib/auth-client";

const googleEnabled = process.env.NEXT_PUBLIC_GOOGLE_AUTH === "1";

export default function AccountMenu() {
  const { data: session } = authClient.useSession();
  if (!session) return null;

  if (session.user.isAnonymous) {
    return (
      <div className="flex items-baseline gap-4 border-l border-rule pl-5 text-sm text-ink-soft">
        <span>Guest</span>
        {googleEnabled && (
          <button
            type="button"
            onClick={() => authClient.signIn.social({ provider: "google" })}
            className="font-medium text-signal hover:underline hover:underline-offset-4"
          >
            Sign in with Google
          </button>
        )}
      </div>
    );
  }

  return (
    <div className="flex items-baseline gap-4 border-l border-rule pl-5 text-sm text-ink-soft">
      <span className="max-w-[16ch] truncate text-ink">{session.user.name}</span>
      <button
        type="button"
        onClick={async () => {
          await authClient.signOut();
          tokenCache.clear();
        }}
        className="hover:text-ink"
      >
        Sign out
      </button>
    </div>
  );
}
