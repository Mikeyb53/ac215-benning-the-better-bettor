import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";
import { AccessCodeError, api, getAccessCode, setAccessCode, type Game, type Week, type WeekWindow } from "../api";
import { AccessCodeForm, EmptyState, ErrorBanner } from "../components/Notices";
import { Agreement, CompactAgreement } from "../components/Agreement";
import { OddsHistory } from "../components/OddsHistory";
import { ContestHeading } from "../components/ContestHeading";
import { TeamSearch } from "../components/TeamSearch";
import { AskMike } from "../components/AskMike";
import { matchGameintel, type MatchedGame } from "../gamedayMatch";
import { loadGamedayFeed } from "../gamedayFeed";
import { resolveGametimeConflicts } from "../gametimeConflicts";
import { comparisons } from "../gametimeComparison";
import { comparisonProbabilities } from "../comparisonProbabilities";
import { localDay, localTime } from "../localKickoff";
import { gameWeek, overlappingGameintelWeeks } from "../gameWeeks";
import { matchTeamColors, parseTeamColors, type TeamColors } from "../teamColors";
import {
  SubscriberAccessError, subscriberRequest, type GamedayDetail, type Quote, type UpcomingGame,
} from "../subscriberApi";
import { useSubscriberSession } from "../useSubscriberSession";
import { SEASON } from "./ThisWeek";

const PAGE_SIZE = 10;
const MAX_CONCURRENT = 2;
const button = "rounded-lg bg-crimson px-4 py-2 font-semibold text-on-crimson hover:bg-crimson-dark disabled:opacity-50";
const iconButton = "flex h-10 w-10 items-center justify-center rounded-lg border border-field text-ink hover:bg-field focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-crimson";
const date = (value: string) => new Date(value).toLocaleString();
const kickoff = (game: UpcomingGame) => game.display_commence_time ?? game.commence_time;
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
  { status: "error"; message: string } | { status: "ready"; games: Game[]; uncalibrated: boolean; modelWeight: number | undefined };

function latestQuote(quotes: Quote[]): Quote | undefined {
  return quotes.reduce<Quote | undefined>((latest, quote) => {
    const time = Date.parse(quote.snapshot_timestamp);
    if (!Number.isFinite(time)) return latest;
    return !latest || time > Date.parse(latest.snapshot_timestamp) ? quote : latest;
  }, undefined);
}

function selectedQuote(quotes: Quote[], bookmakerKey?: string): Quote | undefined {
  return quotes.find((quote) => quote.bookmaker_key === bookmakerKey)
    ?? latestQuote(quotes.filter((quote) => quote.bookmaker_key === "draftkings"))
    ?? latestQuote(quotes);
}

function Analysis({ game, detail, gameintel }: { game: UpcomingGame; detail: GamedayDetail; gameintel?: MatchedGame }) {
  return <section className="mt-4 border-t border-line pt-4" aria-label="Game analysis">
    <h3 className="font-bold">Market Intelligence analysis</h3>
    <p className="text-sm text-muted">Liwei contest: {matchup(game)}</p>
    <p className="text-sm text-muted">As of {date(detail.as_of)} · Ridge score forecast, separate from Gameintel’s legacy regression model.</p>
    {gameintel?.original_orientation && <p className="text-sm text-muted">Gameintel lists {gameintel.original_orientation.away} at {gameintel.original_orientation.home}; scores are aligned to the market home and away teams without recalculating the forecast.</p>}
    {detail.forecast.prediction
      ? <p className="text-sm font-semibold">Projected scores: {number(detail.forecast.prediction.home_points)} home / {number(detail.forecast.prediction.away_points)} away</p>
      : <p className="text-sm text-warn">Forecast unavailable: {detail.forecast.message || detail.forecast.reason || detail.forecast.status}</p>}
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
  const [gameTab, setGameTab] = useState<"upcoming" | "started" | number>("upcoming");
  const [teamColors, setTeamColors] = useState<TeamColors>({});
  const [colorsError, setColorsError] = useState("");
  const [animateAgreement, setAnimateAgreement] = useState(true);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [chatGame, setChatGame] = useState<string | null>(null);
  const [cardOpen, setCardOpen] = useState<Record<string, boolean>>({});
  const [bookmakers, setBookmakers] = useState<Record<string, string>>({});
  const [details, setDetails] = useState<Record<string, DetailState>>({});
  const detailsRef = useRef(details);
  detailsRef.current = details;
  const [intel, setIntel] = useState<IntelState>({ status: "loading" });
  const [intelRetry, setIntelRetry] = useState(0);
  const weekCache = useRef(new Map<number | "upcoming", Promise<Week>>());
  const windowsCache = useRef<Promise<WeekWindow[]> | null>(null);

  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    setError("");
    setGames(null);
    setDetails({});
    setCardOpen({});
    setPage(0);
    loadGamedayFeed((path) => request(path, controller.signal))
      .then((items) => { if (active) setGames(items); })
      .catch((e: Error) => { if (active) setError(e.message); });
    return () => { active = false; controller.abort(); };
  }, [request, listRetry]);

  useEffect(() => {
    let active = true;
    api.teamColors(SEASON).then((data) => {
      if (active) { setTeamColors(parseTeamColors(data)); setColorsError(""); }
    }).catch(() => { if (active) setColorsError("Team colors unavailable; unmatched helmets use neutral colors."); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!games) return;
    const feedGames = games;
    let active = true;
    setIntel({ status: "loading" });
    async function load() {
      try {
        const status = await api.status();
        if (status.access_code_required && !getAccessCode() && !session) {
          if (active) setIntel({ status: "needs-code", wrong: false });
          return;
        }
        let weeks: (number | "upcoming")[] = ["upcoming"];
        const offsets = typeof gameTab === "number" ? [gameTab] : [...new Set(feedGames.filter((game) =>
          (gameTab === "started" ? game.game_status === "started" : game.game_status !== "started")
          && (gameWeek(game, new Date()) ?? 0) <= 0).map((game) => gameWeek(game, new Date()) ?? 0))];
        if (offsets.length) {
          if (!windowsCache.current) {
            windowsCache.current = api.weekWindows(SEASON, session?.credential).then((response) => {
              if (!Array.isArray(response.windows)) throw new Error("Gameintel returned an invalid week calendar.");
              return response.windows;
            }).catch((error: unknown) => { windowsCache.current = null; throw error; });
          }
          const windows = await windowsCache.current;
          const overlapping = [...new Set(offsets.flatMap((offset) => overlappingGameintelWeeks(windows, offset, new Date())))];
          if (typeof gameTab === "number" && !overlapping.length) throw new Error("No Gameintel calendar windows cover this week.");
          weeks = typeof gameTab === "number" ? overlapping : ["upcoming", ...overlapping];
        }
        if (!active) return;
        const slates = await Promise.all(weeks.map((week) => {
          const cached = weekCache.current.get(week);
          if (cached) return cached;
          const pending = api.week(SEASON, week === "upcoming" ? undefined : week, false, session?.credential).then((result) => {
            if (!Array.isArray(result.games) || (typeof week === "number" && result.week !== week)) {
              throw new Error("Gameintel returned an invalid game list.");
            }
            return result;
          }).catch((error: unknown) => { weekCache.current.delete(week); throw error; });
          weekCache.current.set(week, pending);
          return pending;
        }));
        const predictions = slates.flatMap((slate) => slate.games);
        const seen = new Set<number>();
        const unique = predictions.filter((game) => {
          if (game.game_id == null) return true;
          if (seen.has(game.game_id)) return false;
          seen.add(game.game_id);
          return true;
        });
        if (active) setIntel({ status: "ready", games: unique,
          uncalibrated: status.uncalibrated === true, modelWeight: status.settings?.model_weight });
      } catch (error) {
        if (!active) return;
        if (error instanceof SubscriberAccessError) {
          signOut();
          setIntel({ status: "error", message: error.message });
        } else if (error instanceof AccessCodeError) setIntel({ status: "needs-code", wrong: true });
        else setIntel({ status: "error", message: error instanceof Error ? error.message : "Gameintel scores unavailable." });
      }
    }
    void load();
    return () => { active = false; };
  }, [intelRetry, gameTab, session, games, signOut]);

  const matches = useMemo(() => games && intel.status === "ready" ? matchGameintel(games, intel.games) : new Map<string, MatchedGame>(), [games, intel]);
  const now = new Date();
  const weekOffsets = Array.from({ length: Math.max(0, ...(games ?? []).map((game) => gameWeek(game, now) ?? 0)) },
    (_, index) => index + 1);
  const resolvedGames = useMemo(() => {
    const now = new Date();
    const tabGames = (games ?? []).filter((game) => {
      const week = gameWeek(game, now);
      if (typeof gameTab === "number") return week === gameTab;
      return (week === null || week <= 0)
        && (gameTab === "started" ? game.game_status === "started" : game.game_status !== "started");
    });
    return resolveGametimeConflicts(tabGames, matches);
  }, [games, gameTab, matches]);
  const filteredGames = useMemo(() => {
    const query = search.trim().toLocaleLowerCase();
    return resolvedGames.games.filter((game) => matchup(game).toLocaleLowerCase().includes(query));
  }, [resolvedGames, search]);
  const researchKey = JSON.stringify(filteredGames.map((game) => game.game_id));

  useEffect(() => {
    if (!games) return;
    let active = true;
    const controller = new AbortController();
    const queue: string[] = JSON.parse(researchKey);
    const pending = queue.filter((id) => detailsRef.current[id]?.status !== "ready");
    let next = 0;
    async function worker() {
      while (active && next < pending.length) {
        const id = pending[next++];
        setDetails((current) => ({ ...current, [id]: { status: "loading" } }));
        try {
          const detail = await request<GamedayDetail>(`gameday/games/${encodeURIComponent(id)}`, controller.signal);
          if (active) setDetails((current) => ({ ...current, [id]: { status: "ready", detail } }));
        } catch (error) {
          if (active) setDetails((current) => ({ ...current, [id]: {
            status: "error", message: error instanceof Error ? error.message : "Game analysis unavailable.",
          } }));
        }
      }
    }
    for (let i = 0; i < Math.min(MAX_CONCURRENT, pending.length); i++) void worker();
    return () => { active = false; controller.abort(); };
  }, [games, researchKey, request, detailRetry]);

  const orderedGames = useMemo(() => {
    const byKickoff = [...filteredGames].sort((a, b) => {
      const aTime = Date.parse(kickoff(a));
      const bTime = Date.parse(kickoff(b));
      return (Number.isFinite(aTime) ? aTime : Infinity) - (Number.isFinite(bTime) ? bTime : Infinity);
    });
    return byKickoff.filter((game) => {
      const state = details[game.game_id];
      if (intel.status !== "ready" || state?.status !== "ready") {
        return true;
      }
      const quote = selectedQuote(state.detail.quotes, bookmakers[game.game_id]);
      const picks = comparisons(matches.get(game.game_id), state.detail, quote);
      return ![picks.moneyline, picks.spread].some(
        (comparison) => Object.values(comparison).filter((pick) => pick === null).length >= 2,
      );
    });
  }, [filteredGames, details, intel.status, matches, bookmakers]);
  const hiddenCount = filteredGames.length - orderedGames.length;
  const currentPage = Math.min(page, Math.max(0, Math.ceil(orderedGames.length / PAGE_SIZE) - 1));
  useEffect(() => {
    if (page !== currentPage) setPage(currentPage);
  }, [page, currentPage]);
  const visible = orderedGames.slice(currentPage * PAGE_SIZE, (currentPage + 1) * PAGE_SIZE);
  const visibleGroups = new Map<string, UpcomingGame[]>();
  for (const game of visible) {
    const day = localDay(kickoff(game));
    visibleGroups.set(day, [...(visibleGroups.get(day) ?? []), game]);
  }
  return <>
    {intel.status === "needs-code" && <AccessCodeForm wrong={intel.wrong} onSubmit={(code) => {
      setAccessCode(code); setIntelRetry((value) => value + 1);
    }} />}
    {intel.status === "error" && <ErrorBanner message={`Gameintel scores: ${intel.message}`} onRetry={() => setIntelRetry((n) => n + 1)} />}
    {error && <ErrorBanner message={error} onRetry={() => setListRetry((n) => n + 1)} />}
    {!games && !error && <p role="status">Loading games…</p>}
    {games && <div className="flex flex-wrap items-center justify-between gap-3">
      <div role="group" aria-label="Game status" className="flex flex-wrap gap-2">
        {(["upcoming", "started", ...weekOffsets] as const).map((tab) => <button key={tab} type="button"
          aria-pressed={gameTab === tab}
          className={`rounded-full border px-4 py-2 text-sm font-semibold ${gameTab === tab
            ? "border-crimson bg-crimson text-on-crimson" : "border-field bg-card text-ink"}`}
          onClick={() => { setGameTab(tab); setPage(0); setExpanded(null); }}>
          {tab === "upcoming" ? "Upcoming" : tab === "started" ? "Started" : `${tab}+wk`}
        </button>)}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={animateAgreement}
          onChange={(event) => setAnimateAgreement(event.target.checked)} />Animate agreement</label>
        <TeamSearch label="Search teams" value={search} onChange={(value) => { setSearch(value); setPage(0); setExpanded(null); }} />
      </div>
    </div>}
    {games?.length === 0 && <EmptyState title="No games">The canonical feed has no eligible scheduled or recently started contests.</EmptyState>}
    {games && games.length > 0 && filteredGames.length === 0 && <p>
      {search.trim() ? "No teams match your search in this tab." : `No ${typeof gameTab === "number" ? `${gameTab}+wk` : gameTab} games.`}
    </p>}
    {filteredGames.length > 0 && orderedGames.length === 0 && <p>No games to show: all matching games have two or more undecided picks in a comparison.</p>}
    {filteredGames.length > 0 && (intel.status === "loading" || filteredGames.some((game) =>
      !details[game.game_id] || details[game.game_id].status === "loading")) &&
      <p role="status" className="text-sm text-muted">Checking games as analysis loads; cards may disappear or move between pages.</p>}
    <div className="grid items-start gap-4">
      {[...visibleGroups].map(([day, dayGames]) => <section key={day} className="grid gap-4">
      <h2 className="m-0 text-xl font-bold">{day}</h2>
      {dayGames.map((game) => {
        const state = details[game.game_id];
        const detail = state?.status === "ready" ? state.detail : undefined;
        const quote = detail ? selectedQuote(detail.quotes, bookmakers[game.game_id]) : undefined;
        const gameintel = matches.get(game.game_id);
        const picks = comparisons(gameintel, detail, quote);
        const probabilities = comparisonProbabilities(gameintel, detail, quote, intel.status === "loading", !state || state.status === "loading",
          { modelWeight: intel.status === "ready" ? intel.modelWeight : undefined });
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
        const isCardOpen = cardOpen[game.game_id] ?? false;
        const cardId = `game-card-details-${game.game_id}`;
        const nodeStatuses = {
          GI: intel.status === "loading" ? "Loading" : intel.status === "error" ? "Gameintel unavailable"
            : intel.status === "needs-code" ? "Access code required" : undefined,
          MI: !state || state.status === "loading" ? "Loading" : state.status === "error" ? "Analysis failed" : undefined,
          BM: !state || state.status === "loading" ? "Loading" : state.status === "error" ? "Analysis failed" : undefined,
        };
        return <article key={game.game_id} className="rounded-2xl border border-line bg-card p-5 shadow-sm" aria-label={matchup(game)}>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <h3 className="m-0 flex min-w-0 flex-1 flex-wrap items-center gap-2 text-lg font-bold">
              <ContestHeading game={game} gameintel={gameintel}
                awayColors={gameintel?.away_colors ?? matchTeamColors(game.away_team, teamColors)}
                homeColors={gameintel?.home_colors ?? matchTeamColors(game.home_team, teamColors)} />
            </h3>
            <div role="group" aria-label="Game actions" className="ml-auto flex shrink-0 gap-2">
              {Date.parse(kickoff(game)) > Date.now() && <button type="button"
                className="rounded-lg border border-field px-3 text-sm font-semibold text-crimson"
                aria-expanded={chatGame === game.game_id}
                onClick={() => setChatGame(chatGame === game.game_id ? null : game.game_id)}>askDilzafer</button>}
              <button type="button" className={iconButton} aria-label={isOpen ? "Close analysis" : "View analysis"}
                title={isOpen ? "Close analysis" : "View analysis"} aria-expanded={isOpen} aria-controls={id}
                onClick={() => {
                  if (!isOpen) setCardOpen((current) => ({ ...current, [game.game_id]: true }));
                  setExpanded(isOpen ? null : game.game_id);
                }}>
                <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M12 6c-2-2-5-2-9-1v14c4-1 7-1 9 1m0-14c2-2 5-2 9-1v14c-4-1-7-1-9 1m0-14v14" />
                </svg>
              </button>
              <Link className={iconButton} to={`/gameplan?game=${encodeURIComponent(game.game_id)}`}
                aria-label="Create paper plan" title="Create paper plan">
                <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M14 3H5v18h14v-7M14 3v5h5M14 3l5 5M8 12h5M8 16h4M18 12v8m-4-4h8" />
                </svg>
              </Link>
              <button type="button" className={iconButton}
                aria-label={`${isCardOpen ? "Collapse" : "Expand"} ${matchup(game)}`}
                title={isCardOpen ? "Collapse game" : "Expand game"}
                aria-expanded={isCardOpen} aria-controls={cardId}
                onClick={() => {
                  setCardOpen((current) => ({ ...current, [game.game_id]: !isCardOpen }));
                  if (isCardOpen && isOpen) setExpanded(null);
                }}>
                <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d={isCardOpen ? "M6 15l6-6 6 6" : "M6 9l6 6 6-6"} />
                </svg>
              </button>
            </div>
          </div>
          <p className="mt-1 text-sm text-muted">Kickoff: <time dateTime={kickoff(game)}>{localTime(kickoff(game))}</time>
            {game.game_status === "started" && " · Started (final status unknown)"}</p>
          {!isCardOpen && <div className="mt-3 grid gap-2 sm:grid-cols-2" role="group" aria-label="Compact odds comparisons">
            <CompactAgreement title="Moneyline" picks={picks.moneyline} home={gameintel?.home_team ?? game.home_team}
              away={gameintel?.away_team ?? game.away_team} statuses={nodeStatuses} probabilities={probabilities.moneyline}
              homeColors={gameintel?.home_colors ?? matchTeamColors(game.home_team, teamColors)} awayColors={gameintel?.away_colors ?? matchTeamColors(game.away_team, teamColors)} animate={animateAgreement} />
            <CompactAgreement title="Spread" picks={picks.spread} home={gameintel?.home_team ?? game.home_team}
              away={gameintel?.away_team ?? game.away_team} statuses={nodeStatuses} probabilities={probabilities.spread}
              homeColors={gameintel?.home_colors ?? matchTeamColors(game.home_team, teamColors)} awayColors={gameintel?.away_colors ?? matchTeamColors(game.away_team, teamColors)} animate={animateAgreement} />
          </div>}
          {state?.status === "error" && <ErrorBanner message={state.message} onRetry={() => setDetailRetry((n) => n + 1)} />}
          <div id={cardId} hidden={!isCardOpen}>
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
            <div className="mt-2 grid gap-2 md:grid-cols-2">
              <Agreement title="Moneyline" picks={picks.moneyline} home={gameintel?.home_team ?? game.home_team} away={gameintel?.away_team ?? game.away_team} values={moneylineValues}
                homeColors={gameintel?.home_colors ?? matchTeamColors(game.home_team, teamColors)} awayColors={gameintel?.away_colors ?? matchTeamColors(game.away_team, teamColors)} probabilities={probabilities.moneyline} animate={animateAgreement} />
              <Agreement title="Spread" picks={picks.spread} home={gameintel?.home_team ?? game.home_team} away={gameintel?.away_team ?? game.away_team} values={spreadValues}
                homeColors={gameintel?.home_colors ?? matchTeamColors(game.home_team, teamColors)} awayColors={gameintel?.away_colors ?? matchTeamColors(game.away_team, teamColors)} probabilities={probabilities.spread} animate={animateAgreement} />
            </div>
          </div>
          <div id={id} hidden={!isOpen}>{isOpen && (detail ? <>
            <Analysis game={game} detail={detail} gameintel={gameintel} />
            <OddsHistory gameId={game.game_id} intel={gameintel} detail={detail} quote={quote} request={request}
              giModelWeight={intel.status === "ready" ? intel.modelWeight : undefined} />
          </> : <p role="status" className="text-sm">{state?.status === "error" ? "Analysis unavailable. Retry above." : "Loading game analysis…"}</p>)}</div>
          </div>
          {chatGame === game.game_id && Date.parse(kickoff(game)) > Date.now()
            && <AskMike key={`${session?.subscriber_id}-${game.game_id}`} game={game} bookmakerKey={quote?.bookmaker_key}
              bookmakerStatus={state?.status ?? "loading"} />}
        </article>;
      })}</section>)}
    </div>
    {orderedGames.length > 0 && <div className="flex items-center gap-3">
      <button className={button} disabled={currentPage === 0} onClick={() => { setExpanded(null); setPage(currentPage - 1); }}>Previous games</button>
      <span className="text-sm">Games {currentPage * PAGE_SIZE + 1}–{Math.min((currentPage + 1) * PAGE_SIZE, orderedGames.length)} of {orderedGames.length}</span>
      <button className={button} disabled={(currentPage + 1) * PAGE_SIZE >= orderedGames.length} onClick={() => { setExpanded(null); setPage(currentPage + 1); }}>Next games</button>
    </div>}
    <section aria-label="Gametime notes" className="border-t border-line pt-4 text-xs text-muted">
      <details>
      <summary className="cursor-pointer font-semibold">Disclaimer</summary>
      <p>Odds are observed pregame snapshots, not executable prices. {intel.status === "ready" && intel.uncalibrated ? "Gameintel is uncalibrated and experimental." : ""}</p>
      {games && games.length > 0 && <>
      <p>Week tabs use local Monday–Sunday calendar weeks. Future tabs load overlapping Gameintel weeks; Mike picks can still be unavailable for skipped or unmatched games. Helmet colors use best-effort team-name matches and may be incorrect. {colorsError}</p>
      {resolvedGames.suppressed > 0 && <p>Schedule conflicts: {resolvedGames.suppressed} {resolvedGames.suppressed === 1 ? "game is" : "games are"} hidden in this tab because a team appears more than once. A unique Gameintel match is preferred; otherwise the earliest kickoff is shown. Team names and Gameintel matches are not verified.</p>}
      {hiddenCount > 0 && <p>{hiddenCount} {hiddenCount === 1 ? "game is" : "games are"} hidden because at least two picks are undecided in a moneyline or spread comparison.</p>}
      <p>Edges connect agreeing sides; spread models use the selected bookmaker’s line and Pavlos indicates its favorite. Pushes and ties are undecided.</p>
      <p>Bars: away, home, then push. Tiny segments may not fit a label. Mike's spread uses the displayed score margin, model uncertainty and configured weight, blended with the selected book’s no-vig prices at its line. It approximates continuous outcomes and does not model pushes; the opponent-colored segment is the selected side’s not-cover complement. Pavlos's spread probabilities are conditional on no push. Liwei is a current unvalidated research estimate; Mike is experimental and its name match is unverified.</p>
      {visible.map((game) => {
        const state = details[game.game_id];
        if (state?.status !== "ready") return null;
        const detail = state.detail;
        const matched = matches.get(game.game_id);
        const afterCutoff = Date.parse(detail.as_of) >= Date.parse(game.commence_time);
        if (!afterCutoff && !matched && !detail.forecast.probability_note && !detail.warnings.length) return null;
        return <div key={game.game_id} className="mt-2">
          <p className="font-semibold">{matchup(game)}</p>
          {afterCutoff && <p>This analysis was computed after the conservative pregame cutoff; it is not a frozen pregame forecast.</p>}
          {matched && <p>Unverified Gameintel name match: {matched.away_team} at {matched.home_team}</p>}
          {detail.forecast.probability_note && <p>{detail.forecast.probability_note}</p>}
          {detail.warnings.map((warning) => <p key={warning}>{warning}</p>)}
        </div>;
      })}
      </>}
      </details>
    </section>
  </>;
}
