import { useEffect, useMemo, useState, type ReactNode } from "react";
import { SessionContext, type SessionContextValue, type SubscriberSession } from "./useSubscriberSession";

export function SubscriberSessionProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<SubscriberSession | null>(null);
  const [expired, setExpired] = useState(false);

  useEffect(() => {
    if (!session) return;
    const timer = window.setTimeout(() => {
      setSession(null);
      setExpired(true);
    }, Math.max(0, session.session_expires_at * 1000 - Date.now()));
    return () => window.clearTimeout(timer);
  }, [session]);

  const value = useMemo<SessionContextValue>(() => ({
    session,
    expired,
    start: (next) => { setExpired(false); setSession(next); },
    signOut: () => { setSession(null); setExpired(false); },
  }), [session, expired]);
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}
