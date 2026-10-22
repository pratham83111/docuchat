"use client";

import { useEffect, useRef, useState } from "react";
import { authClient, tokenCache } from "@/lib/auth-client";

// Every visitor gets a session: without one, start a guest session before showing the app.
export default function AuthGate({ children }: { children: React.ReactNode }) {
  const { data: session, isPending, error } = authClient.useSession();
  const [failed, setFailed] = useState(false);
  const signingIn = useRef(false);

  const userId = session?.user.id;

  useEffect(() => {
    if (isPending || error) return;
    if (userId) {
      signingIn.current = false;
      return;
    }
    // No session (first visit or just signed out): any cached token belongs to someone else.
    tokenCache.clear();
    if (signingIn.current) return;
    signingIn.current = true;
    authClient.signIn
      .anonymous()
      .then(({ error: signInError }) => {
        if (signInError) setFailed(true);
      })
      .catch(() => setFailed(true));
  }, [isPending, error, userId]);

  if (failed || error) {
    return <Status>Could not start a session. Refresh the page to try again.</Status>;
  }
  if (!userId) return <Status>Starting your session…</Status>;
  // Keyed by user so the app starts fresh when the account changes.
  return <div key={userId} className="flex flex-1 flex-col">{children}</div>;
}

function Status({ children }: { children: React.ReactNode }) {
  return (
    <main className="mx-auto flex w-full max-w-6xl flex-1 px-5 pt-8">
      <p role="status" className="text-sm text-ink-soft">
        {children}
      </p>
    </main>
  );
}
