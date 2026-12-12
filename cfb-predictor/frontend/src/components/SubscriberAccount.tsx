import { useEffect, useRef, useState } from "react";
import { useSubscriberSession } from "../useSubscriberSession";

type GoogleResponse = { credential: string };
type GoogleIdentity = {
  accounts: {
    id: {
      initialize: (options: { client_id: string; callback: (response: GoogleResponse) => void }) => void;
      renderButton: (element: HTMLElement, options: { theme: string; size: string }) => void;
      disableAutoSelect: () => void;
    };
  };
};
declare global {
  interface Window { google?: GoogleIdentity }
}

type Account = { subscriber_id: string; session_expires_at: number; display_name: string };
type Flow = "login" | "signup";

export function SubscriberAccount() {
  const [flow, setFlow] = useState<Flow | null>(null);
  const [acknowledged, setAcknowledged] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const googleButton = useRef<HTMLDivElement>(null);
  const { session, expired, start, signOut } = useSubscriberSession();

  useEffect(() => {
    if (!flow || (flow === "signup" && !acknowledged)) return;
    let active = true;
    let script: HTMLScriptElement | undefined;
    const showError = (message: string) => { if (active) setError(message); };
    async function initialize() {
      try {
        const response = await fetch("/api/subscriber/config", { cache: "no-store" });
        if (!response.ok) throw new Error("Subscriber sign-in is currently unavailable.");
        const config: { oauth_client_id?: string } = await response.json();
        if (!config.oauth_client_id || !window.google || !googleButton.current || !active) {
          throw new Error("Google sign-in could not be initialized.");
        }
        window.google.accounts.id.initialize({
          client_id: config.oauth_client_id,
          callback: async ({ credential }) => {
            if (!active) return;
            setBusy(true);
            setError("");
            try {
              const result = await fetch(flow === "signup" ? "/api/subscriber/signup" : "/api/subscriber/me", {
                method: flow === "signup" ? "POST" : "GET",
                headers: {
                  Authorization: `Bearer ${credential}`,
                  ...(flow === "signup" ? { "Content-Type": "application/json" } : {}),
                },
                ...(flow === "signup" ? { body: JSON.stringify({ paper_only_acknowledged: true }) } : {}),
                cache: "no-store",
              });
              if (!result.ok) {
                if (result.status === 403) throw new Error("Your subscriber account is not approved or is unavailable. Contact the Better Bettor team.");
                if (result.status === 401) throw new Error("Your Google sign-in expired or could not be verified. Try again.");
                throw new Error("Subscriber sign-in is currently unavailable. Try again later.");
              }
              const body: Account = await result.json();
              if (!body.subscriber_id || typeof body.display_name !== "string" || !body.display_name.trim()
                  || !Number.isFinite(body.session_expires_at) || body.session_expires_at * 1000 <= Date.now()) {
                throw new Error("The subscriber service returned an invalid or expired session.");
              }
              if (active) {
                start({ ...body, credential });
                setFlow(null);
              }
            } catch (e) {
              showError(e instanceof Error ? e.message : "Subscriber sign-in failed.");
            } finally {
              if (active) setBusy(false);
            }
          },
        });
        googleButton.current.replaceChildren();
        window.google.accounts.id.renderButton(googleButton.current, { theme: "outline", size: "large" });
      } catch (e) {
        showError(e instanceof Error ? e.message : "Google sign-in could not be initialized.");
      }
    }
    if (window.google) {
      void initialize();
    } else {
      script = document.createElement("script");
      script.src = "https://accounts.google.com/gsi/client";
      script.async = true;
      script.onload = () => { void initialize(); };
      script.onerror = () => showError("Google sign-in could not be loaded.");
      document.head.appendChild(script);
    }
    return () => {
      active = false;
      script?.remove();
    };
  }, [flow, acknowledged, start]);

  function choose(next: Flow) {
    setError("");
    setAcknowledged(false);
    setFlow(next);
  }

  return (
    <div className="relative">
      {session ? (
        <div className="flex items-center gap-2 text-sm">
          <span className="max-w-40 truncate" title={session.display_name}>{session.display_name}</span>
          <button type="button" onClick={() => { window.google?.accounts.id.disableAutoSelect(); signOut(); }}
            aria-label="Sign out" title="Sign out"
            className="flex h-10 w-10 items-center justify-center rounded-lg border border-field bg-card">
            <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M10 17v3H4V4h6v3M14 8l4 4-4 4M8 12h10" />
            </svg>
          </button>
        </div>
      ) : (
        <div className="flex gap-2">
          <button type="button" onClick={() => choose("login")} className="rounded-lg border border-field bg-card px-3 py-2">Log in</button>
          <button type="button" onClick={() => choose("signup")} className="rounded-lg bg-crimson px-3 py-2 text-on-crimson">Sign up</button>
        </div>
      )}
      {!flow && (error || expired) && <p role="status" className="text-sm text-crimson">{error || "Your Google session expired. Log in again."}</p>}
      {flow && (
        <section aria-label={flow === "signup" ? "Subscriber sign up" : "Subscriber login"}
          className="absolute right-0 z-10 mt-2 w-80 max-w-[90vw] rounded-xl border border-line bg-card p-4 shadow-lg">
          <div className="flex items-center justify-between gap-2">
            <h2 className="m-0 text-lg font-bold">{flow === "signup" ? "Sign up" : "Log in"}</h2>
            <button type="button" onClick={() => { setFlow(null); setBusy(false); }} aria-label="Close account panel">✕</button>
          </div>
          <p className="text-sm text-muted">
            {flow === "signup" ? "A staff-preapproved Google email is required." : "Use the Google account registered with Better Bettor."}
          </p>
          <p className="text-sm text-muted">Subscribers can view Gameintel predictions, use Gametime, save their own paper Gameplans, and review results in Gamehut. Data refresh and analyst tools require the staff access code when configured.</p>
          {flow === "signup" && (
            <label className="flex gap-2 text-sm">
              <input type="checkbox" checked={acknowledged} onChange={(e) => setAcknowledged(e.target.checked)} />
              I understand this platform is for paper tracking only.
            </label>
          )}
          {error && <p role="alert" className="text-sm text-crimson">{error}</p>}
          {busy && <p role="status" className="text-sm">Verifying account…</p>}
          {(!flow || flow === "login" || acknowledged) && <div ref={googleButton} className="mt-3" />}
        </section>
      )}
    </div>
  );
}
