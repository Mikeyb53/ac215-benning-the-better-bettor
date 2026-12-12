import { useCallback, useEffect, useMemo, useState } from "react";
import { AccessCodeError, api, getAccessCode, setAccessCode, type Status, type Week } from "../api";
import { filterCards, POSTSEASON_BASE, POSTSEASON_WEEKS, weekCards, weekLabel, type Filter } from "../cards";
import { GameCard, GameCardSkeleton } from "../components/GameCard";
import { AccessCodeForm, EmptyState, ErrorBanner, PaperBanner } from "../components/Notices";
import { useSlip } from "../useSlip";
import { useSubscriberSession } from "../useSubscriberSession";
import { SubscriberAccessError } from "../subscriberApi";
import { PageHeading } from "../components/PageHeading";

export const SEASON = 2026;

type Load =
  | { state: "loading"; refreshing?: boolean }
  | { state: "needs-code"; wrong: boolean }
  | { state: "error"; message: string }
  | { state: "ready"; week: Week };

export function ThisWeek() {
  const [status, setStatus] = useState<Status | null>(null);
  const [weekNumber, setWeekNumber] = useState<number | undefined>(undefined);
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const [filter, setFilter] = useState<Filter>("all");
  const [search, setSearch] = useState("");
  const { session, signOut } = useSubscriberSession();
  const slip = useSlip();
  const { setWeek } = slip;

  /** Loads the week; with refresh, the ETL re-scrapes this season's stats from CFBD first. */
  const fetchWeek = useCallback(async (week?: number, refresh = false) => {
    setLoad({ state: "loading", refreshing: refresh });
    try {
      const s = await api.status();
      setStatus(s);
      if (s.access_code_required && !getAccessCode() && (!session || refresh)) {
        setLoad({ state: "needs-code", wrong: false });
        return;
      }
      const loaded = await api.week(SEASON, week, refresh, session?.credential);
      setWeek(loaded);
      setLoad({ state: "ready", week: loaded });
    } catch (e) {
      if (e instanceof SubscriberAccessError) { signOut(); setLoad({ state: "error", message: e.message }); }
      else if (e instanceof AccessCodeError) setLoad({ state: "needs-code", wrong: true });
      else setLoad({ state: "error", message: e instanceof Error ? e.message : String(e) });
    }
  }, [setWeek, session, signOut]);

  useEffect(() => {
    // Load the week on first view and whenever the week picker changes.
    void fetchWeek(weekNumber);
  }, [fetchWeek, weekNumber]);

  const cards = useMemo(() => (load.state === "ready" ? weekCards(load.week) : []), [load]);
  const shown = useMemo(() => filterCards(cards, filter, search), [cards, filter, search]);
  const count = (f: Filter) => filterCards(cards, f, "").length;

  return (
    <>
      <PageHeading eyebrow="Gameintel · College football"
        title={load.state === "ready" ? `${weekLabel(load.week.week)} best bets` : "This week’s best bets"}
        subtitle="Weighing the Odds" />
      <div className="flex flex-wrap items-center justify-end gap-4">
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-sm text-muted">
            Week
            <select value={weekNumber ?? ""} onChange={(e) => setWeekNumber(e.target.value ? Number(e.target.value) : undefined)}
              className="rounded-lg border border-field bg-card px-2.5 py-2 text-ink">
              <option value="">Upcoming</option>
              {Array.from({ length: 16 }, (_, i) => i + 1).map((w) => <option key={w} value={w}>Week {w}</option>)}
              <optgroup label="Bowls & Playoff">
                {Array.from({ length: POSTSEASON_WEEKS }, (_, i) => POSTSEASON_BASE + i + 1).map((w) =>
                  <option key={w} value={w}>{weekLabel(w)}</option>)}
              </optgroup>
            </select>
          </label>
          <button type="button" disabled={load.state === "loading"} onClick={() => void fetchWeek(weekNumber, true)}
            title="Re-download this season's game stats from College Football Data, then predict again"
            className="rounded-lg border border-field bg-card px-3 py-2 text-sm font-semibold text-ink hover:border-ink disabled:opacity-50">
            Refresh data
          </button>
        </div>
      </div>

      {load.state === "loading" && load.refreshing && (
        <p role="status" className="m-0 rounded-xl border border-line bg-panel px-4 py-3 text-sm text-muted">
          <b className="text-ink">Refreshing stats from College Football Data.</b> This re-downloads the whole
          season and can take a few minutes; the games appear when it’s done.
        </p>
      )}

      {load.state === "needs-code" && (
        <AccessCodeForm wrong={load.wrong} onSubmit={(code) => { setAccessCode(code); void fetchWeek(weekNumber); }} />
      )}

      {load.state === "error" && <ErrorBanner message={load.message} onRetry={() => void fetchWeek(weekNumber)} />}

      {load.state === "loading" && (
        <div aria-busy="true" aria-label="Loading this week’s games" className="grid grid-cols-[repeat(auto-fill,minmax(340px,1fr))] gap-4">
          {Array.from({ length: 6 }, (_, i) => <GameCardSkeleton key={i} />)}
        </div>
      )}

      {load.state === "ready" && cards.length === 0 && (
        <EmptyState title="No games to show for this week">
          Either the schedule isn’t out yet or every game has been played. Try another week.
        </EmptyState>
      )}

      {load.state === "ready" && cards.length > 0 && (
        <>
          <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Filter games">
            {(["all", "value", "caution"] as const).map((f) => (
              <button key={f} type="button" aria-pressed={filter === f} onClick={() => setFilter(f)}
                className={`rounded-full border px-3.5 py-2 text-sm ${
                  filter === f ? "border-ink bg-ink font-semibold text-cream" : "border-field bg-card font-medium text-ink"}`}>
                {{ all: "All games", value: "Value bets", caution: "Caution" }[f]} {count(f)}
              </button>
            ))}
            <label className="ml-auto flex">
              <span className="sr-only">Find a team</span>
              <input type="search" placeholder="Find a team" value={search} onChange={(e) => setSearch(e.target.value)}
                className="w-48 rounded-full border border-field bg-card px-3 py-2 text-sm" />
            </label>
          </div>
          {shown.length === 0 ? (
            <EmptyState title="No games match">Clear the search or pick another filter.</EmptyState>
          ) : (
            <div className="grid grid-cols-[repeat(auto-fill,minmax(340px,1fr))] gap-4">
              {shown.map((c) => (
                <GameCard key={c.gameId} card={c} inSlip={slip.has(c.gameId)} onToggleSlip={slip.toggle} />
              ))}
            </div>
          )}
          {status?.paper_mode && <PaperBanner uncalibrated={status.uncalibrated} />}
        </>
      )}
    </>
  );
}
