import { useEffect, useMemo, useState } from "react";
import { api, AccessCodeError, getAccessCode, setAccessCode, type Game } from "../api";
import { matchGameintel } from "../gamedayMatch";
import { SubscriberAccessError, subscriberRequest, type ComparisonSnapshot, type GamedayDetail, type Preview, type SavedProbability, type SavedProjection, type ScenarioRow } from "../subscriberApi";
import { useSubscriberSession } from "../useSubscriberSession";
import { SEASON } from "../pages/ThisWeek";
import { AccessCodeForm, ErrorBanner } from "./Notices";
import { WinProbabilityBars } from "./WinProbabilityBars";
import { ContestHeading } from "./ContestHeading";
import { impliedProbability as implied } from "../moneylineProbability";
import { comparisonProbabilities, type NodeProbability } from "../comparisonProbabilities";
import type { Quote } from "../subscriberApi";
import { localDay, localTime } from "../localKickoff";
import { comparisons } from "../gametimeComparison";

type Intel = { status: "loading" } | { status: "needs-code"; wrong: boolean } |
  { status: "error"; message: string } | { status: "ready"; games: Game[]; modelWeight: number | undefined };
type Research = { status: "loading" } | { status: "error"; message: string } |
  { status: "ready"; detail: GamedayDetail };

function american(value: number | null | undefined) {
  return typeof value === "number" && Number.isFinite(value) && Math.abs(value) >= 100
    ? `${value > 0 ? "+" : ""}${value}` : "—";
}

function net(value: number | null | undefined) {
  if (implied(value) === null || value == null) return "—";
  return `$${(value > 0 ? value / 100 : 100 / -value).toFixed(2)}`;
}

function line(value: number | null | undefined) {
  return typeof value === "number" && Number.isFinite(value) ? `${value > 0 ? "+" : ""}${value}` : "—";
}

function savedProbability(value: NodeProbability): SavedProbability | null {
  return value.kind === "outcomes" || value.kind === "partial" ? value : null;
}

function savedPrediction(home: number | undefined, away: number | undefined): SavedProjection | null {
  return typeof home === "number" && Number.isFinite(home) && home >= 0 && home <= 1000
    && typeof away === "number" && Number.isFinite(away) && away >= 0 && away <= 1000
    ? { home_points: home, away_points: away } : null;
}

export function GameplanPreview({ preview, selected, toggle, save, busy, giGames, giModelWeight, teamFilter, singleGame = false }: {
  preview: Preview; selected: { row_key: string; side: "home" | "away" }[];
  toggle: (key: string, side: "home" | "away") => void;
  save: (contestId: string, snapshot: ComparisonSnapshot) => void; busy: boolean;
  giGames?: Game[]; giModelWeight?: number; teamFilter?: string; singleGame?: boolean;
}) {
  const { session, signOut } = useSubscriberSession();
  const [intel, setIntel] = useState<Intel>({ status: "loading" });
  const [research, setResearch] = useState<Record<string, Research>>({});
  const [retry, setRetry] = useState(0);
  const [bookmakers, setBookmakers] = useState<Record<string, string>>({});
  const contests = useMemo(() => Object.entries(preview.contests).sort(([, a], [, b]) =>
    Date.parse(a.game.commence_time) - Date.parse(b.game.commence_time)), [preview]);
  const activeGi = giGames ?? (intel.status === "ready" ? intel.games : undefined);
  const intelMatches = useMemo(() => activeGi ? matchGameintel(
    contests.map(([id, { game }]) => ({ ...game, game_id: id })), activeGi,
  ) : new Map<string, Game>(), [contests, activeGi]);

  useEffect(() => {
    if (giGames) return;
    let active = true;
    setIntel({ status: "loading" });
    async function load() {
      try {
        const status = await api.status();
        if (status.access_code_required && !getAccessCode() && !session) {
          if (active) setIntel({ status: "needs-code", wrong: false });
          return;
        }
        const week = await api.week(SEASON, undefined, false, session?.credential);
        if (!Array.isArray(week.games)) throw new Error("Gameintel returned an invalid game list.");
        if (active) setIntel({ status: "ready", games: week.games, modelWeight: status.settings?.model_weight });
      } catch (error) {
        if (!active) return;
        if (error instanceof SubscriberAccessError) {
          signOut();
          setIntel({ status: "error", message: error.message });
        } else if (error instanceof AccessCodeError) setIntel({ status: "needs-code", wrong: true });
        else setIntel({ status: "error", message: error instanceof Error ? error.message : "Gameintel probabilities unavailable." });
      }
    }
    void load();
    return () => { active = false; };
  }, [retry, giGames, session, signOut]);

  useEffect(() => {
    if (!session) return;
    const credential = session.credential;
    let active = true;
    const controller = new AbortController();
    setResearch({});
    let next = 0;
    async function worker() {
      while (active && next < contests.length) {
        const [id, { game }] = contests[next++];
        if (!game.game_id || !["exact", "reconciled"].includes(game.mapping_status ?? "")) {
          if (active) setResearch((current) => ({ ...current, [id]: { status: "error", message: "No verified game identifier." } }));
          continue;
        }
        setResearch((current) => ({ ...current, [id]: { status: "loading" } }));
        try {
          const detail = await subscriberRequest<GamedayDetail>(credential, `gameday/games/${encodeURIComponent(game.game_id)}`, undefined, controller.signal);
          if (detail.game.canonical_contest_id !== id) throw new Error("Game identity does not match the preview.");
          if (active) setResearch((current) => ({ ...current, [id]: { status: "ready", detail } }));
        } catch (error) {
          if (!active || (error instanceof DOMException && error.name === "AbortError")) continue;
          if (error instanceof SubscriberAccessError) signOut();
          setResearch((current) => ({ ...current, [id]: { status: "error", message: error instanceof Error ? error.message : "Research probability unavailable." } }));
        }
      }
    }
    for (let i = 0; i < Math.min(2, contests.length); i++) void worker();
    return () => { active = false; controller.abort(); };
  }, [contests, session, signOut]);

  const cards = contests.map(([id, { game }]) => {
    const rows = preview.rows.filter((row) => row.canonical_contest_id === id);
    const books = new Map<string, ScenarioRow[]>();
    rows.forEach((row) => books.set(row.quote.bookmaker_key, [...(books.get(row.quote.bookmaker_key) ?? []), row]));
    const matchedGame = intelMatches.get(id);
    const mi = research[id];
    const detail = mi?.status === "ready" ? mi.detail : undefined;
    const miLoading = !mi || mi.status === "loading";
    const latestBook = [...books].sort((a, b) => Date.parse(b[1][0].quote.snapshot_timestamp)
      - Date.parse(a[1][0].quote.snapshot_timestamp))[0]?.[0];
    const bookKey = bookmakers[id] && books.has(bookmakers[id]) ? bookmakers[id] : latestBook;
    const quote: Quote | undefined = bookKey ? books.get(bookKey)?.[0].quote : undefined;
    const matchingQuote = quote && detail?.quotes?.find((candidate) =>
      candidate.bookmaker_key === quote.bookmaker_key && candidate.home_spread === quote.home_spread
      && candidate.away_spread === quote.away_spread);
    const enriched = quote && { ...quote, research_cover_probability: matchingQuote?.research_cover_probability };
    const modelWeight = giGames ? giModelWeight : intel.status === "ready" ? intel.modelWeight : undefined;
    const probabilities = comparisonProbabilities(matchedGame, detail, enriched, !giGames && intel.status === "loading", false, { modelWeight });
    if (miLoading) {
      probabilities.moneyline.MI = { kind: "loading" };
      probabilities.spread.MI = { kind: "loading" };
    }
    const values = [...Object.values(probabilities.moneyline), ...Object.values(probabilities.spread)];
    const giPrediction = savedPrediction(matchedGame?.predicted_score?.[matchedGame.home_team], matchedGame?.predicted_score?.[matchedGame.away_team]);
    const miPrediction = savedPrediction(detail?.forecast.prediction?.home_points, detail?.forecast.prediction?.away_points);
    const snapshot: ComparisonSnapshot = {
      contest_id: id,
      gi: { prediction: giPrediction, moneyline: giPrediction ? savedProbability(probabilities.moneyline.GI) : null, spread: {} },
      mi: { prediction: miPrediction, moneyline: miPrediction ? savedProbability(probabilities.moneyline.MI) : null, spread: {} },
      mi_as_of: detail?.as_of && Number.isFinite(Date.parse(detail.as_of)) ? detail.as_of : null,
    };
    for (const row of rows.filter((item) => selected.some((selection) => selection.row_key === item.key))) {
      const currentQuote = detail?.quotes?.find((candidate) =>
        candidate.bookmaker_key === row.quote.bookmaker_key && candidate.home_spread === row.quote.home_spread
        && candidate.away_spread === row.quote.away_spread);
      const saved = comparisonProbabilities(matchedGame, detail, {
        ...row.quote, research_cover_probability: currentQuote?.research_cover_probability,
      }, false, false, { modelWeight });
      snapshot.gi.spread[row.key] = giPrediction ? savedProbability(saved.spread.GI) : null;
      snapshot.mi.spread[row.key] = miPrediction ? savedProbability(saved.spread.MI) : null;
    }
    return { id, game, rows, books, matchedGame, bookKey, probabilities,
      snapshot,
      loading: (!giGames && intel.status === "loading") || miLoading,
      unavailable: values.some((value) => value.kind === "unavailable") };
  });
  const groups = new Map<string, typeof cards>();
  for (const card of cards) {
    if (giGames) {
      const quote = card.bookKey ? card.books.get(card.bookKey)?.[0].quote : undefined;
      const picks = comparisons(card.matchedGame, undefined, quote);
      if (!singleGame && (!card.matchedGame || !picks.moneyline.GI || !picks.spread.GI)) continue;
      if (teamFilter && !`${card.game.away_team} ${card.game.home_team}`.toLocaleLowerCase().includes(teamFilter.trim().toLocaleLowerCase())) continue;
    }
    const day = localDay(card.game.commence_time);
    groups.set(day, [...(groups.get(day) ?? []), card]);
  }

  return <>
    {!giGames && intel.status === "needs-code" && <AccessCodeForm wrong={intel.wrong} onSubmit={(code) => { setAccessCode(code); setRetry((n) => n + 1); }} />}
    {!giGames && intel.status === "error" && <ErrorBanner message={`Mike probability: ${intel.message}`} onRetry={() => setRetry((n) => n + 1)} />}
    {giGames && !groups.size && <p>No Mike-eligible games match this selection.</p>}
    {[...groups].map(([day, games]) => <section key={day} className="flex flex-col gap-3">
      <h2 className="m-0 text-xl font-bold">{day}</h2>
      {(games.some((card) => card.loading) ? games : [...games].sort((a, b) => Number(a.unavailable) - Number(b.unavailable)))
        .map(({ id, game, rows, books, matchedGame, bookKey, probabilities, snapshot, loading }) => {
        const selectedCount = selected.filter((item) => rows.some((row) => row.key === item.row_key)).length;
        return <article key={id} className="rounded-2xl border border-line bg-card p-5" aria-label={`${game.away_team} at ${game.home_team}`}>
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h3 className="m-0 flex flex-wrap items-center gap-2 text-lg font-bold">
              <ContestHeading game={game} gameintel={matchedGame} />
            </h3>
            <div className="flex items-center gap-2">
              <time className="text-sm text-muted" dateTime={game.commence_time}>{localTime(game.commence_time)}</time>
              <button type="button" className="flex h-10 w-10 items-center justify-center rounded-lg border border-field text-ink disabled:opacity-50"
                aria-label={`Save paper plan for ${game.away_team} at ${game.home_team}`}
                title={`Save paper plan (${selectedCount} selected)`} disabled={busy || loading || !selectedCount} onClick={() => save(id, snapshot)}>
                <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M5 3h12l3 3v15H4V3zm3 0v6h8V3M8 21v-8h8v8" />
                </svg>
              </button>
            </div>
          </div>
          {!books.size && <div className="mt-4 grid gap-4 md:grid-cols-2">
            {(["moneyline", "spread"] as const).map((market) => <section key={market} aria-label={`${market === "moneyline" ? "Moneyline" : "Spread"} comparison`}>
              <h4 className="mb-2 font-semibold">{market === "moneyline" ? "Moneyline" : "Spread"}</h4>
              <WinProbabilityBars title={market === "moneyline" ? "Moneyline" : "Spread"} away={game.away_team} home={game.home_team}
                probabilities={probabilities[market]} awayColor={matchedGame?.away_colors?.[0]} homeColor={matchedGame?.home_colors?.[0]} />
            </section>)}
          </div>}
          {books.size > 0 && <label className="mt-4 block text-sm">Bookmaker
            <select className="ml-2 rounded border border-field bg-card p-1" value={bookKey}
              onChange={(event) => setBookmakers((current) => ({ ...current, [id]: event.target.value }))} disabled={busy}>
              {[...books].map(([key, rows]) => <option key={key} value={key}
                disabled={!!giGames && !singleGame && comparisons(matchedGame, undefined, rows[0].quote).spread.GI === null}>
                {rows[0].quote.bookmaker_title || key}{giGames && comparisons(matchedGame, undefined, rows[0].quote).spread.GI === null ? " (Mike pick unavailable)" : ""}
              </option>)}
            </select>
          </label>}
          {selectedCount > 0 && <p className="text-sm">{selectedCount} selected · ${selectedCount}.00 paper exposure (all bookmakers)</p>}
          {selectedCount > 0 && loading && <p role="status" className="text-sm text-muted">Waiting for comparison estimates before saving…</p>}
          {[...books].filter(([key]) => key === bookKey).map(([key, bookRows]) => {
            const quote = bookRows[0].quote;
            return <section key={key} className="mt-4 border-t border-line pt-3" aria-label={`${quote.bookmaker_title || key} prices`}>
              <h4 className="m-0 font-semibold">{quote.bookmaker_title || key}</h4>
              <div className="mt-3 grid gap-5 md:grid-cols-2">{(["moneyline", "spread"] as const).map((market) => {
                const title = market === "moneyline" ? "Moneyline" : "Spread";
                return <section key={market} className="min-w-0" aria-label={`${title} comparison`}>
                <h5 className="mb-2 font-semibold">{title}</h5>
                <WinProbabilityBars title={title} away={game.away_team} home={game.home_team}
                  probabilities={probabilities[market]} awayColor={matchedGame?.away_colors?.[0]} homeColor={matchedGame?.home_colors?.[0]} />
              <div className="mt-3 overflow-x-auto"><table className="w-full min-w-[340px] text-left text-sm [&_td]:px-1 [&_th]:px-1">
                <thead><tr><th>Team</th><th>{title}</th>{market === "spread" && <th>Price</th>}<th>$1 win / loss</th></tr></thead>
                <tbody>{(["away", "home"] as const).map((side) => {
                  const ml = quote[`${side}_h2h_price`];
                  const sp = quote[`${side}_spread_price`];
                  const homeLine = quote.home_spread;
                  const awayLine = quote.away_spread;
                  const spreadAvailable = typeof homeLine === "number" && Number.isFinite(homeLine)
                    && typeof awayLine === "number" && Number.isFinite(awayLine) && homeLine === -awayLine;
                  const mlRow = bookRows.find((row) => row.market === "moneyline");
                  const spreadRow = bookRows.find((row) => row.market === "spread");
                  const checkbox = (row: ScenarioRow | undefined, available: boolean, label: string) =>
                    <input type="checkbox" className="mr-1" aria-label={`${label}: ${game[`${side}_team`]} · $1 paper`}
                      disabled={busy || !row || !available} checked={!!row && selected.some((item) => item.row_key === row.key && item.side === side)}
                      onChange={() => { if (row) toggle(row.key, side); }} />;
                  return <tr key={side} className="border-t border-line"><th className="py-2">{game[`${side}_team`]}</th>
                    {market === "moneyline" ? <>
                      <td>{checkbox(mlRow, implied(ml) !== null && Number.isInteger(ml), "Moneyline")}{american(ml)}</td>
                      <td>{net(ml)} / {implied(ml) === null ? "—" : "$-1.00"}</td>
                    </> : <>
                      <td>{checkbox(spreadRow, spreadAvailable && implied(sp) !== null && Number.isInteger(sp), "Spread")}{line(quote[`${side}_spread`])}</td>
                      <td>{american(sp)}</td><td>{spreadAvailable ? net(sp) : "—"} / {spreadAvailable && implied(sp) !== null ? "$-1.00" : "—"}</td>
                    </>}</tr>;
                })}</tbody>
              </table></div></section>;
              })}</div>
            </section>;
          })}
        </article>;
      })}
    </section>)}
    <section aria-label="Gameplan comparison notes" className="border-t border-line pt-4 text-sm text-muted">
      <details>
      <summary className="cursor-pointer font-semibold">Disclaimer</summary>
      <p>{preview.notice}</p>
      <p>Preview expires {new Date(preview.expires_at).toLocaleString()}. Only latest snapshots are shown; unavailable prices cannot be saved. Each selected side is a separate $1 paper stake.</p>
      <p>Times are local. Prices are the latest eligible pregame snapshot per bookmaker, not executable. Win/loss values are conditional net for a $1 paper stake, not expected value. Spread pushes return $0 net.</p>
      <p>Bars are ordered away, home, then push. Mike (Gameintel) uses approximate team-name matching and experimental estimates. Reversed home/away matches are aligned to the market without recalculating the forecast for the venue. Mike's spread blends its displayed score margin and configured model weight with the selected bookmaker's no-vig spread prices. It uses a continuous approximation that does not model pushes; the opponent-colored segment is the selected side's not-cover complement. Liwei (Market Intelligence) is a current, unvalidated research estimate, not the frozen Gameplan forecast. Available Mike and Liwei comparison values are saved as unverified client-supplied snapshots, separate from settlement. Pavlos's bookmaker probabilities are no-vig; spread is conditional on no push. Quotes may be stale.</p>
      <p>Unavailable probability bars are hidden. After loading, games missing any probability move to the bottom of their date; changing bookmakers can change the order.</p>
      </details>
      {contests.filter(([id]) => !giGames || [...groups.values()].some((items) => items.some((item) => item.id === id)))
        .map(([id, { game, no_quote_reason }]) => <div key={id} className="text-warn">
        {research[id]?.status === "error" && <p>{game.away_team} at {game.home_team}: Liwei probability unavailable: {research[id].message}</p>}
        {no_quote_reason && <p>{game.away_team} at {game.home_team}: {no_quote_reason}</p>}
      </div>)}
    </section>
  </>;
}
