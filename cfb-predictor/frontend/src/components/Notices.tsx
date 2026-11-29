import { useState, type FormEvent } from "react";

export function PaperBanner({ uncalibrated = false }: { uncalibrated?: boolean }) {
  return (
    <div role="note" className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl border border-warn-line bg-warn-tint px-4 py-3 text-sm text-warn">
      <b>Paper picks.</b>
      <span>{uncalibrated
        ? "Legacy model with uncalibrated default settings. Probabilities and EV are experimental, not validated estimates. Paper tracking only, not advice."
        : "Our 2025 backtest found no edge over the closing line, so picks are tracked as an experiment, not advice."}</span>
    </div>
  );
}

export function ErrorBanner({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-crimson/30 bg-crimson-tint px-4 py-3 text-sm text-crimson-dark">
      <span><b>Something went wrong.</b> {message}</span>
      {onRetry && (
        <button type="button" onClick={onRetry}
          className="rounded-lg border border-crimson bg-card px-3 py-1.5 font-semibold text-crimson">
          Try again
        </button>
      )}
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <div className="rounded-2xl border border-dashed border-field bg-card p-8 text-center">
      <p className="m-0 text-lg font-semibold">{title}</p>
      {children && <p className="mx-auto mt-2 max-w-md text-sm text-muted">{children}</p>}
    </div>
  );
}

export function AccessCodeForm({ wrong, onSubmit }: { wrong: boolean; onSubmit: (code: string) => void }) {
  const [code, setCode] = useState("");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (code.trim()) onSubmit(code.trim());
  };
  return (
    <form onSubmit={submit} className="mx-auto flex w-full max-w-md flex-col gap-3 rounded-2xl border border-line bg-card p-6">
      <h2 className="m-0 text-xl font-bold">Enter the access code</h2>
      <p className="m-0 text-sm text-muted">Predictions call paid services, so this app is limited to the team and course staff.</p>
      <label className="flex flex-col gap-1 text-sm font-medium">
        Access code
        <input type="password" autoComplete="off" value={code} onChange={(e) => setCode(e.target.value)}
          className="rounded-lg border border-field px-3 py-2.5 text-base" />
      </label>
      {wrong && <p role="alert" className="m-0 text-sm font-semibold text-crimson">That code isn’t right. Try again.</p>}
      <button type="submit" className="rounded-[10px] bg-crimson px-4 py-2.5 font-semibold text-on-crimson hover:bg-crimson-dark">
        Continue
      </button>
    </form>
  );
}
