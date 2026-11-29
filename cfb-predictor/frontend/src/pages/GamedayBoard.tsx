import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";
import { AccessCodeError, api, getAccessCode, setAccessCode, type Game } from "../api";
import { AccessCodeForm, EmptyState, ErrorBanner } from "../components/Notices";
import { Agreement } from "../components/Agreement";
import { OddsHistory } from "../components/OddsHistory";
import { matchGameintel } from "../gamedayMatch";
import { comparisons } from "../gametimeComparison";
import {
  SubscriberAccessError, subscriberRequest, type GamedayDetail, type Quote, type UpcomingGame,
} from "../subscriberApi";
import { useSubscriberSession } from "../useSubscriberSession";
import { SEASON } from "./ThisWeek";

const PAGE_SIZE = 10;
const MAX_CONCURRENT = 2;
const button = "rounded-lg bg-crimson px-4 py-2 font-semibold text-on-crimson hover:bg-crimson-dark disabled:opacity-50";
const date = (value: string) => new Date(value).toLocaleString();
const matchup = (game: UpcomingGame) => `${game.away_team} at ${game.home_team}`;
const number = (value: number | null | undefined) =>
  typeof value === "number" && Number.isFinite(value) ? value.toFixed(1) : "Unavailable";
const scoreNumber = (value: number | null | undefined) =>
  typeof value === "number" && Number.isFinite(value) ? value.toFixed(1) : "—";
const price = (value: number | null) => value === null ? "Unavailable" : value > 0 ? `+${value}` : `${value}`;
const compactNumber = (value: number | null | undefined, signed = false) =>
  typeof value === "number" && Number.isFinite(value) ? `${signed && value > 0 ? "+" : ""}${value}` : "—";
const spreadValue = (line: number | null | undefined, odds: number | null | undefined) =>
  `${compactNumber(line, true)} (${compactNumber(odds, true)})`;
function projectedSpread(away: number | null | undefined, home: number | null | undefined): string[] {
  if (typeof away !== "number" || !Number.isFinite(away) || typeof home !== "number" || !Number.isFinite(home)) {
    return ["— / —", "Total: —"];
  }
  const signed = (value: number) => {
    const rounded = Number(value.toFixed(1));
    return `${rounded > 0 ? "+" : ""}${rounded.toFixed(1)}`;
  };
  const difference = home - away;
  const total = home + away;
  if (!Number.isFinite(difference) || !Number.isFinite(total)) return ["— / —", "Total: —"];
  return [`${signed(difference)} / ${signed(-difference)}`, `Total: ${total.toFixed(1)}`];
}

type DetailState = { status: "loading" } | { status: "error"; message: string } | { status: "ready"; detail: GamedayDetail };
type IntelState = { status: "loading" } | { status: "needs-code"; wrong: boolean } |
  { status: "error"; message: string } | { status: "ready"; games: Game[]; week: number; uncalibrated: boolean };

function latestQuote(quotes: Quote[]): Quote | undefined {
  return quotes.reduce<Quote | undefined>((latest, quote) => {
    const time = Date.parse(quote.snapshot_timestamp);
    if (!Number.isFinite(time)) return latest;
    return !latest || time > Date.parse(latest.snapshot_timestamp) ? quote : latest;
  }, undefined);
}

function Analysis({ detail, gameintel, afterCutoff }: { detail: GamedayDetail; gameintel?: Game; afterCutoff: boolean }) {
  return <section className="mt-4 border-t border-line pt-4" aria-label="Game analysis">
    <h3 className="font-bold">Market Intelligence analysis</h3>
    <p className="text-sm text-muted">As of {date(detail.as_of)} · Ridge score forecast, separate from Gameintel’s legacy regression model.</p>
    {afterCutoff && <p className="text-sm text-warn">This analysis was computed after the conservative pregame cutoff; it is not a frozen pregame forecast.</p>}
    {gameintel && <p className="text-sm text-muted">Unverified Gameintel name match: {gameintel.away_team} at {gameintel.home_team}</p>}
    {detail.forecast.prediction
      ? <p className="text-sm font-semibold">Projected scores: {number(detail.forecast.prediction.home_points)} home / {number(detail.forecast.prediction.away_points)} away</p>
      : <p className="text-sm text-warn">Forecast unavailable: {detail.forecast.message || detail.forecast.reason || detail.forecast.status}</p>}
    {detail.forecast.probability_note && <p className="text-sm text-muted">{detail.forecast.probability_note}</p>}
    {detail.warnings.map((warning) => <p key={warning} className="text-sm text-warn">{warning}</p>)}
    <h4 className="font-semibold">Observed pregame bookmaker quotes</h4>
    {!detail.quotes.length && <p className="text-sm">No eligible quotes.</p>}
    {detail.quotes.map((quote) => <p key={quote.bookmaker_key} className="border-t border-line py-3 text-sm">
      <b>{quote.bookmaker_title || quote.bookmaker_key}</b> · ML home {price(quote.home_h2h_price)} / away {price(quote.away_h2h_price)}
      {" · "}Spread home {quote.home_spread ?? "Unavailable"} / away {quote.away_spread ?? "Unavailable"}
      {" · "}{quote.freshness} · {date(quote.snapshot_timestamp)}
    </p>)}
  </section>;
}

export function GamedayBoard() {
  const { session, signOut } = useSubscriberSession();
  const request = useCallback(async <T,>(path: string, signal?: AbortSignal): Promise<T> => {
    if (!session) throw new SubscriberAccessError("Log in to access subscriber tools.");
    try {
      return await subscriberRequest<T>(session.credential, path, undefined, signal);
    } catch (error) {
      if (error instanceof SubscriberAccessError) signOut();
      throw error;
    }
  }, [session, signOut]);
  const [games, setGames] = useState<UpcomingGame[] | null>(null);
  const [error, setError] = useState("");
  const [listRetry, setListRetry] = useState(0);
  const [detailRetry, setDetailRetry] = useState(0);
  const [page, setPage] = useState(0);
  const [search, setSearch] = useState("");
  const [gameTab, setGameTab] = useState<"upcoming" | "started">("upcoming");
  const [expanded, setExpanded] = useState<string | null>(null);
  const [bookmakers, setBookmakers] = useState<Record<string, string>>({});
  const [details, setDetails] = useState<Record<string, DetailState>>({});
  const detailsRef = useRef(details);
  detailsRef.current = details;
  const [intel, setIntel] = useState<IntelState>({ status: "loading" });
  const [intelRetry, setIntelRetry] = useState(0);

  useEffect(() => {
    let active = true;
    setError("");
    setGames(null);
    setDetails({});
    setPage(0);
    request<{ items: UpcomingGame[] }>("gameday/games?limit=100")
      .then((data) => { if (active) setGames(data.items); })
      .catch((e: Error) => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [request, listRetry]);

  useEffect(() => {
    let active = true;
    setIntel({ status: "loading" });
    async function load() {
      try {
        const status = await api.status();
        if (status.access_code_required && !getAccessCode()) {
          if (active) setIntel({ status: "needs-code", wrong: false });
          return;
        }
        const week = await api.week(SEASON);
        if (active) setIntel({ status: "ready", games: week.games, week: week.week, uncalibrated: status.uncalibrated === true });
      } catch (error) {
        if (!active) return;
        if (error instanceof AccessCodeError) setIntel({ status: "needs-code", wrong: true });
        else setIntel({ status: "error", message: error instanceof Error ? error.message : "Gameintel scores unavailable." });
      }
    }
    void load();
    return () => { active = false; };
  }, [intelRetry]);

  const filteredGames = useMemo(() => {
    const query = search.trim().toLocaleLowerCase();
    return (games ?? []).filter((game) =>
      (gameTab === "started" ? game.game_status === "started" : game.game_status !== "started")
      && matchup(game).toLocaleLowerCase().includes(query));
  }, [games, search, gameTab]);

  useEffect(() => {
    if (!games) return;
    let active = true;
    const controller = new AbortController();
    const queue = filteredGames.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE)
      .filter((game) => detailsRef.current[game.game_id]?.status !== "ready");
    let next = 0;
    async function worker() {
      while (active && next < queue.length) {
        const game = queue[next++];
        setDetails((current) => ({ ...current, [game.game_id]: { status: "loading" } }));
        try {
          const detail = await request<GamedayDetail>(`gameday/games/${encodeURIComponent(game.game_id)}`, controller.signal);
          if (active) setDetails((current) => ({ ...current, [game.game_id]: { status: "ready", detail } }));
        } catch (error) {
          if (active) setDetails((current) => ({ ...current, [game.game_id]: {
            status: "error", message: error instanceof Error ? error.message : "Game analysis unavailable.",
          } }));
        }
      }
    }
    for (let i = 0; i < Math.min(MAX_CONCURRENT, queue.length); i++) void worker();
    return () => { active = false; controller.abort(); };
  }, [games, filteredGames, page, request, detailRetry]);

  const matches = useMemo(() => games && intel.status === "ready" ? matchGameintel(games, intel.games) : new Map<string, Game>(), [games, intel]);
  const visible = filteredGames.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  return <>
    <p className="text-sm text-muted">Paper analysis only · Odds are observed pregame snapshots, not executable prices. {intel.status === "ready" && intel.uncalibrated ? "Gameintel is uncalibrated and experimental." : ""}</p>
    {intel.status === "needs-code" && <AccessCodeForm wrong={intel.wrong} onSubmit={(code) => {
      setAccessCode(code); setIntelRetry((value) => value + 1);
    }} />}
    {intel.status === "error" && <ErrorBanner message={`Gameintel scores: ${intel.message}`} onRetry={() => setIntelRetry((n) => n + 1)} />}
    {intel.status === "ready" && <details className="text-sm text-muted">
      <summary className="cursor-pointer">About Gameintel matches</summary>
      <p>Gameintel scores use the current Week {intel.week} slate. Unverified name matches require each Gameintel team name to appear in the corresponding market team name, within one UTC day; ambiguous matches are excluded. Market Intelligence and Gameintel are distinct models.</p>
    </details>}
    {error && <ErrorBanner message={error} onRetry={() => setListRetry((n) => n + 1)} />}
    {!games && !error && <p role="status">Loading games…</p>}
    {games && <div role="group" aria-label="Game status" className="flex gap-2">
      {(["upcoming", "started"] as const).map((tab) => <button key={tab} type="button"
        aria-pressed={gameTab === tab}
        className={`rounded-full border px-4 py-2 text-sm font-semibold ${gameTab === tab
          ? "border-crimson bg-crimson text-on-crimson" : "border-field bg-card text-ink"}`}
        onClick={() => { setGameTab(tab); setPage(0); setExpanded(null); }}>
        {tab === "upcoming" ? "Upcoming" : "Started"}
      </button>)}
    </div>}
    {games && <label className="flex max-w-md flex-col gap-1 text-sm font-semibold">
      Search teams
      <input className="w-full rounded-xl border border-field bg-card px-3 py-2 font-normal" placeholder="Find a team" value={search}
        onChange={(event) => { setSearch(event.target.value); setPage(0); setExpanded(null); }} />
    </label>}
    {games?.length === 100 && <p className="text-sm text-muted">Search covers the first 100 eligible games returned by the feed.</p>}
    {games?.length === 0 && <EmptyState title="No games">The canonical feed has no eligible scheduled or recently started contests.</EmptyState>}
    {games && games.length > 0 && filteredGames.length === 0 && <p>
      {search.trim() ? "No teams match your search in this tab." : `No ${gameTab} games.`}
    </p>}
    <div className="grid items-start gap-4 lg:grid-cols-2">
      {visible.map((game) => {
        const state = details[game.game_id];
        const detail = state?.status === "ready" ? state.detail : undefined;
        const quote = detail ? detail.quotes.find((item) => item.bookmaker_key === bookmakers[game.game_id])
          ?? latestQuote(detail.quotes) : undefined;
        const gameintel = matches.get(game.game_id);
        const picks = comparisons(gameintel, detail, quote);
        const afterCutoff = !!detail && Date.parse(detail.as_of) >= Date.parse(game.commence_time);
        const miPrediction = detail?.forecast.prediction;
        const mi = miPrediction
          ? `${scoreNumber(miPrediction.away_points)} / ${scoreNumber(miPrediction.home_points)}`
          : state?.status === "error" ? "Analysis failed" : detail ? "Unavailable" : "Loading…";
        const gi = intel.status === "loading" ? "Loading…" : intel.status === "needs-code" ? "Access code required"
          : intel.status === "error" ? "Unavailable" : gameintel
            ? `${scoreNumber(gameintel.predicted_score[gameintel.away_team])} / ${scoreNumber(gameintel.predicted_score[gameintel.home_team])}`
            : "No unique match";
        const modelValues = { GI: [gi], MI: [mi] };
        const moneylineValues = {
          ...modelValues, BM: quote
            ? [`${compactNumber(quote.away_h2h_price, true)} / ${compactNumber(quote.home_h2h_price, true)}`]
            : [state?.status === "error" ? "Analysis failed" : detail ? "No eligible quote" : "Loading…"],
        };
        const spreadValues = {
          GI: gameintel ? projectedSpread(gameintel.predicted_score[gameintel.away_team], gameintel.predicted_score[gameintel.home_team]) : [gi],
          MI: miPrediction ? projectedSpread(miPrediction.away_points, miPrediction.home_points) : [mi],
          BM: quote
            ? [`${spreadValue(quote.away_spread, quote.away_spread_price)} /`,
               spreadValue(quote.home_spread, quote.home_spread_price)]
            : moneylineValues.BM,
        };
        const isOpen = expanded === game.game_id;
        const id = `analysis-${game.game_id}`;
        return <article key={game.game_id} className="rounded-2xl border border-line bg-card p-5 shadow-sm" aria-label={matchup(game)}>
          <h2 className="m-0 text-lg font-bold">{matchup(game)}</h2>
          <p className="mt-1 text-sm text-muted">Kickoff: {date(game.display_commence_time ?? game.commence_time)}
            {game.game_status === "started" && " · Started (final status unknown)"}</p>
          <div role="group" aria-label="Odds comparisons" className="mt-4">
            {detail && detail.quotes.length > 0 && <label className="block text-sm">
              Bookmakers
              <select className="ml-2 rounded border border-field p-1" value={quote?.bookmaker_key ?? ""}
                onChange={(event) => setBookmakers((current) => ({ ...current, [game.game_id]: event.target.value }))}>
                {detail.quotes.map((item) => <option key={item.bookmaker_key} value={item.bookmaker_key}>
                  {item.bookmaker_title || item.bookmaker_key}
                </option>)}
              </select>
            </label>}
            <div className="mt-2 grid gap-2">
              <Agreement title="Moneyline" picks={picks.moneyline} home={gameintel?.home_team ?? game.home_team} away={gameintel?.away_team ?? game.away_team} values={moneylineValues} />
              <Agreement title="Spread" picks={picks.spread} home={gameintel?.home_team ?? game.home_team} away={gameintel?.away_team ?? game.away_team} values={spreadValues} />
            </div>
          </div>
          <p className="text-xs text-muted">GI = Gameintel · MI = Market Intelligence · BM = bookmaker</p>
          {state?.status === "error" && <ErrorBanner message={state.message} onRetry={() => setDetailRetry((n) => n + 1)} />}
          <div className="mt-4 flex flex-wrap gap-3">
            <button className={button} aria-expanded={isOpen} aria-controls={id} onClick={() => setExpanded(isOpen ? null : game.game_id)}>
              {isOpen ? "Close analysis" : "View analysis"}
            </button>
            <Link className="rounded-lg border border-field px-3 py-2 text-crimson" to={`/gameplan?team=${encodeURIComponent(game.home_team)}`}>Create paper plan</Link>
          </div>
          {isOpen && <div id={id}>{detail ? <>
            <p className="text-xs text-muted">Edges connect agreeing sides; spread models use the selected bookmaker’s line and BM indicates its favorite. Pushes and ties are undecided.</p>
            <Analysis detail={detail} gameintel={gameintel} afterCutoff={afterCutoff} />
            <OddsHistory gameId={game.game_id} intel={gameintel} detail={detail} quote={quote} request={request} />
          </> : <p role="status" className="text-sm">{state?.status === "error" ? "Analysis unavailable. Retry above." : "Loading game analysis…"}</p>}</div>}
        </article>;
      })}
    </div>
    {filteredGames.length > 0 && <div className="flex items-center gap-3">
      <button className={button} disabled={page === 0} onClick={() => { setExpanded(null); setPage((n) => n - 1); }}>Previous games</button>
      <span className="text-sm">Games {page * PAGE_SIZE + 1}–{Math.min((page + 1) * PAGE_SIZE, filteredGames.length)} of {filteredGames.length}</span>
      <button className={button} disabled={(page + 1) * PAGE_SIZE >= filteredGames.length} onClick={() => { setExpanded(null); setPage((n) => n + 1); }}>Next games</button>
    </div>}
  </>;
}
