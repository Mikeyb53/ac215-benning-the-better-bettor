import { useMemo, useState, type FormEvent } from "react";
import { Link } from "react-router";
import { AccessCodeError, api, getAccessCode, setAccessCode, type Allocation, type LockResult, type SizingSettings } from "../api";
import { betLabel, percent, weekLabel } from "../cards";
import { AccessCodeForm, EmptyState, ErrorBanner } from "../components/Notices";
import { useSlip } from "../useSlip";

const money = (x: number) => `${x < 0 ? "−" : ""}$${Math.abs(x).toLocaleString("en-US", { maximumFractionDigits: 2 })}`;

const KELLY = [{ value: 0.25, label: "Quarter (safer)" }, { value: 0.5, label: "Half" }, { value: 1, label: "Full (riskiest)" }];

/** Minutes until kickoff; negative once the game has started, null without a time. */
function minutesToKickoff(iso: string | null, now: number): number | null {
  if (!iso) return null;
  const t = Date.parse(iso);
  return Number.isNaN(t) ? null : (t - now) / 60000;
}

export function BetSlip() {
  const slip = useSlip();
  const [settings, setSettings] = useState<SizingSettings>({ bankroll: 1000, kelly_multiplier: 0.25, max_bet_pct: 0.03, max_total_pct: 0.15 });
  const [allocation, setAllocation] = useState<Allocation | null>(null);
  const [busy, setBusy] = useState<"stakes" | "lock" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [needsCode, setNeedsCode] = useState(false);
  const [locked, setLocked] = useState<LockResult | null>(null);
  const [now] = useState(() => Date.now());

  const picks = useMemo(
    () => (slip.week?.opportunities ?? []).filter((o) => slip.gameIds.includes(o.game_id)),
    [slip.week, slip.gameIds],
  );
  const soon = picks.filter((o) => {
    const m = minutesToKickoff(o.start_date, now);
    return m !== null && m < 60;
  });

  const change = (patch: Partial<SizingSettings>) => {
    setSettings((s) => ({ ...s, ...patch }));
    setAllocation(null);     // stakes must be suggested again for the new settings
  };

  const suggest = async (e: FormEvent) => {
    e.preventDefault();
    setBusy("stakes");
    setError(null);
    try {
      setAllocation(await api.allocate(picks, settings));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const lock = async () => {
    if (!slip.week || !allocation) return;
    setBusy("lock");
    setError(null);
    try {
      setLocked(await api.lock(slip.week, allocation));
      setNeedsCode(false);
      slip.clear();
    } catch (err) {
      if (err instanceof AccessCodeError) setNeedsCode(true);
      else setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  if (locked) {
    return (
      <section className="mx-auto flex w-full max-w-xl flex-col gap-3 rounded-2xl border border-line bg-card p-8 text-center">
        <h1 className="m-0 text-2xl font-bold">Plan locked</h1>
        <p className="m-0 text-muted">
          {locked.bets} {locked.bets === 1 ? "bet" : "bets"}, {money(locked.total_staked)} staked.
          {locked.excluded_started.length > 0 && ` ${locked.excluded_started.length} game(s) had already kicked off and were left out.`}
        </p>
        <p className="m-0 text-sm text-muted">After the games, grade it on the Track record page.</p>
        <Link to="/track" className="mx-auto rounded-[10px] bg-crimson px-4 py-2.5 font-semibold text-on-crimson no-underline">Go to Track record</Link>
      </section>
    );
  }

  if (!slip.week || picks.length === 0) {
    return (
      <EmptyState title="Your bet slip is empty">
        Add bets from <Link to="/" className="font-semibold text-crimson">Gameintel</Link>, then come back to size and lock them.
      </EmptyState>
    );
  }

  const cap = settings.bankroll * settings.max_total_pct;
  return (
    <>
      <h1 className="m-0 text-[32px] font-bold tracking-tight">Bet slip · {weekLabel(slip.week.week)}</h1>
      <div className="flex flex-wrap items-start gap-5">
        <section aria-label="Your bets" className="flex min-w-0 flex-[999_1_480px] flex-col gap-3">
          {picks.map((o) => {
            const staked = allocation?.bets.find((b) => b.game_id === o.game_id);
            return (
              <article key={o.game_id} className="flex flex-col gap-1.5 rounded-xl border border-line bg-card p-4">
                <div className="flex justify-between gap-2">
                  <b className="text-[15px]">{betLabel(o)}</b>
                  <button type="button" onClick={() => { slip.toggle(o.game_id); setAllocation(null); }}
                    aria-label={`Remove ${betLabel(o)}`} className="text-[13px] text-muted hover:text-ink">Remove</button>
                </div>
                <span className="text-[13px] text-muted">{o.matchup} · our chance {percent(o.win_prob)}
                  {o.caution && " · caution: far from the market"}</span>
                <div className="flex justify-between text-sm">
                  <span>{staked ? <>Stake <b>{money(staked.stake)}</b> · to win {money(staked.to_win)}</> :
                    allocation ? <span className="text-muted">No stake: too small an edge for these settings</span> :
                    <span className="text-muted">Stake: suggest stakes to see it</span>}</span>
                  <span className="font-bold text-gain">{percent(o["expected_value_per_$1"], true)} EV</span>
                </div>
              </article>
            );
          })}
          {soon.length > 0 && (
            <p role="note" className="m-0 rounded-xl border border-warn-line bg-warn-tint px-3 py-2.5 text-[13px] text-warn">
              {soon.map((o) => o.matchup).join(", ")} {soon.length === 1 ? "starts" : "start"} within the hour
              or already started. A game that has kicked off is left out when you lock.
            </p>
          )}
        </section>

        <div className="flex min-w-0 flex-[1_1_380px] flex-col gap-4">
          <form onSubmit={suggest} className="grid grid-cols-2 gap-3 rounded-2xl border border-line bg-card p-5">
            <h2 className="col-span-2 m-0 text-base font-bold">Sizing</h2>
            <label className="flex flex-col gap-1 text-[13px] text-muted">
              Bankroll ($)
              <input type="number" min={1} step={1} value={settings.bankroll} required
                onChange={(e) => change({ bankroll: Number(e.target.value) })}
                className="rounded-lg border border-field px-2.5 py-2 text-[15px] text-ink" />
            </label>
            <label className="flex flex-col gap-1 text-[13px] text-muted">
              Kelly sizing
              <select value={settings.kelly_multiplier} onChange={(e) => change({ kelly_multiplier: Number(e.target.value) })}
                className="rounded-lg border border-field bg-card px-2.5 py-2 text-[15px] text-ink">
                {KELLY.map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}
              </select>
            </label>
            <label className="flex flex-col gap-1 text-[13px] text-muted">
              Max per bet (%)
              <input type="number" min={0.5} max={100} step={0.5} value={settings.max_bet_pct * 100} required
                onChange={(e) => change({ max_bet_pct: Number(e.target.value) / 100 })}
                className="rounded-lg border border-field px-2.5 py-2 text-[15px] text-ink" />
            </label>
            <label className="flex flex-col gap-1 text-[13px] text-muted">
              Max for the week (%)
              <input type="number" min={1} max={100} step={1} value={settings.max_total_pct * 100} required
                onChange={(e) => change({ max_total_pct: Number(e.target.value) / 100 })}
                className="rounded-lg border border-field px-2.5 py-2 text-[15px] text-ink" />
            </label>
            <button type="submit" disabled={busy !== null || !(settings.bankroll > 0)}
              className="col-span-2 rounded-[10px] border border-crimson bg-card px-4 py-2.5 font-semibold text-crimson disabled:opacity-50">
              {busy === "stakes" ? "Working…" : "Suggest stakes"}
            </button>
          </form>

          {allocation && (
            <section aria-label="If you bet this plan" className="flex flex-col gap-2.5 rounded-2xl bg-panel p-5">
              <h2 className="m-0 text-sm font-bold">If you bet this plan (simulated)</h2>
              <div className="grid grid-cols-3 gap-2 text-center">
                <div className="flex flex-col"><span className="text-2xl font-bold">{money(allocation.total_staked)}</span>
                  <span className="text-xs text-muted">staked of {money(cap)} cap</span></div>
                <div className="flex flex-col"><span className="text-2xl font-bold">
                  {allocation.prob_losing_week === undefined ? "–" : percent(allocation.prob_losing_week)}</span>
                  <span className="text-xs text-muted">chance of a losing week</span></div>
                <div className="flex flex-col"><span className="text-2xl font-bold">{money(allocation.expected_profit)}</span>
                  <span className="text-xs text-muted">expected profit</span></div>
              </div>
              {allocation.profit_10th_percentile !== undefined && allocation.profit_90th_percentile !== undefined && (
                <span className="text-center text-xs text-muted">
                  8 in 10 simulated weeks land between {money(allocation.profit_10th_percentile)} and {money(allocation.profit_90th_percentile)}
                </span>
              )}
            </section>
          )}

          {error && <ErrorBanner message={error} />}
          {needsCode && (
            <AccessCodeForm wrong={!!getAccessCode()} onSubmit={(code) => { setAccessCode(code); void lock(); }} />
          )}

          <button type="button" onClick={() => void lock()} disabled={!allocation || allocation.bets.length === 0 || busy !== null}
            className="rounded-xl bg-crimson px-4 py-3.5 text-base font-bold text-on-crimson hover:bg-crimson-dark disabled:opacity-40">
            {busy === "lock" ? "Locking…" : `Lock plan for ${weekLabel(slip.week.week)}`}
          </button>
          <p className="m-0 text-center text-xs text-muted">
            {allocation ? "A locked plan can’t be changed, so the track record stays honest." : "Suggest stakes first, then lock."}
          </p>
        </div>
      </div>
      <details className="border-t border-line pt-4 text-xs text-muted">
        <summary className="cursor-pointer font-semibold">Disclaimer</summary>
        <p>Paper picks: this tracks the model, it isn’t advice.</p>
      </details>
    </>
  );
}
