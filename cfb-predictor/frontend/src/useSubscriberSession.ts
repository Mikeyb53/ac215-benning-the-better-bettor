import { createContext, useContext } from "react";

export type SubscriberSession = {
  subscriber_id: string;
  session_expires_at: number;
  credential: string;
  display_name: string;
};

export type SessionContextValue = {
  session: SubscriberSession | null;
  expired: boolean;
  start: (session: SubscriberSession) => void;
  signOut: () => void;
};

export const SessionContext = createContext<SessionContextValue | null>(null);

export function useSubscriberSession(): SessionContextValue {
  const value = useContext(SessionContext);
  if (!value) throw new Error("SubscriberSessionProvider is required.");
  return value;
}
