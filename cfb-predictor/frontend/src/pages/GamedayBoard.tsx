import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";
import { AccessCodeError, api, getAccessCode, setAccessCode, type Game } from "../api";
import { AccessCodeForm, EmptyState, ErrorBanner } from "../components/Notices";
import { Agreement, CompactAgreement } from "../components/Agreement";
import { OddsHistory } from "../components/OddsHistory";
import { ContestHeading } from "../components/ContestHeading";
import { TeamSearch } from "../components/TeamSearch";
import { matchGameintel } from "../gamedayMatch";
import { comparisons } from "../gametimeComparison";
import { comparisonProbabilities } from "../comparisonProbabilities";
import { localDay, localTime } from "../localKickoff";
import { weekLabel } from "../cards";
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
  { status: "error"; message: string } | { status: "ready"; games: Game[]; week: number; uncalibrated: boolean };

function latestQuote(quotes: Quote[]): Quote | undefined {
  return quotes.reduce<Quote | undefined>((latest, quote) => {
    const time = Date.parse(quote.snapshot_timestamp);
    if (!Number.isFinite(time)) return latest;
    return !latest || time > Date.parse(latest.snapshot_timestamp) ? quote : latest;
  }, undefined);
}

function Analysis({ game, detail, gameintel, afterCutoff }: { game: UpcomingGame; detail: GamedayDetail; gameintel?: Game; afterCutoff: boolean }) {
  return <section className="mt-4 border-t border-line pt-4" aria-label="Game analysis">
    <h3 className="font-bold">Market Intelligence analysis</h3>
    <p className="text-sm text-muted">MI contest: {matchup(game)}</p>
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
  const [gameTab, setGameTab] = useState<"upcoming" | "started" | "trueup">("upcoming");
  const [animateAgreement, setAnimateAgreement] = useState(true);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [cardOpen, setCardOpen] = useState<Record<string, boolean>>({});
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
    setCardOpen({});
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
        if (!Array.isArray(week.games)) throw new Error("Gameintel returned an invalid game list.");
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

  const candidates = useMemo(() => {
    const query = search.trim().toLocaleLowerCase();
    return (games ?? []).filter((game) => matchup(game).toLocaleLowerCase().includes(query));
  }, [games, search]);
  const researchQueue = useMemo(() => intel.status === "ready" || gameTab === "trueup" ? candidates
    : candidates.filter((game) => gameTab === "started" ? game.game_status === "started" : game.game_status !== "started"),
  [candidates, gameTab, intel.status]);

  useEffect(() => {
    if (!games) return;
    let active = true;
    const controller = new AbortController();
    const queue = researchQueue.filter((game) => detailsRef.current[game.game_id]?.status !== "ready");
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
  }, [games, researchQueue, request, detailRetry]);

  const matches = useMemo(() => games && intel.status === "ready" ? matchGameintel(games, intel.games) : new Map<string, Game>(), [games, intel]);
  const filteredGames = useMemo(() => candidates.filter((game) => {
    let trueup = false;
    if (intel.status === "ready") {
      const gameintel = matches.get(game.game_id);
      const state = details[game.game_id];
      const detail = state?.status === "ready" ? state.detail : undefined;
      const quote = detail?.quotes.find((item) => item.bookmaker_key === bookmakers[game.game_id])
        ?? (detail ? latestQuote(detail.quotes) : undefined);
      const picks = comparisons(gameintel, detail, quote);
      trueup = !gameintel || picks.moneyline.GI === null || (detail !== undefined && picks.spread.GI === null);
    }
    if (gameTab === "trueup") return trueup;
    return !trueup && (gameTab === "started" ? game.game_status === "started" : game.game_status !== "started");
  }), [candidates, intel.status, matches, details, bookmakers, gameTab]);
  const orderedGames = useMemo(() => {
    const groups = new Map<string, { regular: UpcomingGame[]; undecided: UpcomingGame[] }>();
    const byKickoff = [...filteredGames].sort((a, b) => {
      const aTime = Date.parse(kickoff(a));
      const bTime = Date.parse(kickoff(b));
      return (Number.isFinite(aTime) ? aTime : Infinity) - (Number.isFinite(bTime) ? bTime : Infinity);
    });
    const undecidedIds = new Set<string>();
    for (const game of byKickoff) {
      const day = localDay(kickoff(game));
      const group = groups.get(day) ?? { regular: [], undecided: [] };
      groups.set(day, group);
      const state = details[game.game_id];
      if (intel.status !== "ready" || state?.status !== "ready") {
        group.regular.push(game);
        continue;
      }
      const quote = state.detail.quotes.find((item) => item.bookmaker_key === bookmakers[game.game_id])
        ?? latestQuote(state.detail.quotes);
      const picks = comparisons(matches.get(game.game_id), state.detail, quote);
      const mostlyUndecided = [picks.moneyline, picks.spread].some(
        (comparison) => Object.values(comparison).filter((pick) => pick === null).length >= 2,
      );
      (mostlyUndecided ? group.undecided : group.regular).push(game);
      if (mostlyUndecided) undecidedIds.add(game.game_id);
    }
    return { games: [...groups.values()].flatMap((group) => [...group.regular, ...group.undecided]), undecided: undecidedIds };
  }, [filteredGames, details, intel.status, matches, bookmakers]);
  const currentPage = Math.min(page, Math.max(0, Math.ceil(filteredGames.length / PAGE_SIZE) - 1));
  useEffect(() => {
    if (page !== currentPage) setPage(currentPage);
  }, [page, currentPage]);
  const visible = orderedGames.games.slice(currentPage * PAGE_SIZE, (currentPage + 1) * PAGE_SIZE);
  const visibleGroups = new Map<string, UpcomingGame[]>();
  for (const game of visible) {
    const day = localDay(kickoff(game));
    visibleGroups.set(day, [...(visibleGroups.get(day) ?? []), game]);
  }
  return <>
    <p className="text-sm text-muted">Odds are observed pregame snapshots, not executable prices. {intel.status === "ready" && intel.uncalibrated ? "Gameintel is uncalibrated and experimental." : ""}</p>
    {intel.status === "needs-code" && <AccessCodeForm wrong={intel.wrong} onSubmit={(code) => {
      setAccessCode(code); setIntelRetry((value) => value + 1);
    }} />}
    {intel.status === "error" && <ErrorBanner message={`Gameintel scores: ${intel.message}`} onRetry={() => setIntelRetry((n) => n + 1)} />}
    {intel.status === "ready" && <details className="text-sm text-muted">
      <summary className="cursor-pointer">About Gameintel matches</summary>
      <p>Gameintel scores use the current {weekLabel(intel.week)} slate. Unverified name matches require each Gameintel team name to appear in the corresponding market team name, within one UTC day; ambiguous matches are excluded. Market Intelligence and Gameintel are distinct models.</p>
    </details>}
    {error && <ErrorBanner message={error} onRetry={() => setListRetry((n) => n + 1)} />}
    {!games && !error && <p role="status">Loading games…</p>}
    {games && <div className="flex flex-wrap items-center justify-between gap-3">
      <div role="group" aria-label="Game status" className="flex flex-wrap gap-2">
        {(["upcoming", "started", "trueup"] as const).map((tab) => <button key={tab} type="button"
          aria-pressed={gameTab === tab}
          className={`rounded-full border px-4 py-2 text-sm font-semibold ${gameTab === tab
            ? "border-crimson bg-crimson text-on-crimson" : "border-field bg-card text-ink"}`}
          onClick={() => { setGameTab(tab); setPage(0); setExpanded(null); }}>
          {tab === "upcoming" ? "Upcoming" : tab === "started" ? "Started" : "TRUEUP"}
        </button>)}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={animateAgreement}
          onChange={(event) => setAnimateAgreement(event.target.checked)} />Animate agreement</label>
        <TeamSearch label="Search teams" value={search} onChange={(value) => { setSearch(value); setPage(0); setExpanded(null); }} />
      </div>
    </div>}
    {games?.length === 100 && <p className="text-sm text-muted">Search covers the first 100 eligible games returned by the feed.</p>}
    {games?.length === 0 && <EmptyState title="No games">The canonical feed has no eligible scheduled or recently started contests.</EmptyState>}
    {games && games.length > 0 && filteredGames.length === 0 && <p>
      {gameTab === "trueup" && intel.status === "loading" ? "Loading Gameintel to identify TRUEUP games."
        : gameTab === "trueup" && intel.status !== "ready" ? "TRUEUP requires Gameintel data to identify unavailable games."
        : gameTab === "trueup" && researchQueue.some((game) => !details[game.game_id] || details[game.game_id].status === "loading")
          ? "Checking games for missing GI picks."
        : search.trim() ? "No teams match your search in this tab." : `No ${gameTab === "trueup" ? "TRUEUP" : gameTab} games.`}
    </p>}
    {filteredGames.length > 0 && (intel.status === "loading" || filteredGames.some((game) =>
      !details[game.game_id] || details[game.game_id].status === "loading")) &&
      <p role="status" className="text-sm text-muted">Ordering games as analysis loads; cards may move between pages.</p>}
    <div className="grid items-start gap-4">
      {[...visibleGroups].map(([day, dayGames]) => <section key={day} className="grid gap-4">
      <h2 className="m-0 text-xl font-bold">{day}</h2>
      {dayGames.map((game) => {
        const state = details[game.game_id];
        const detail = state?.status === "ready" ? state.detail : undefined;
        const quote = detail ? detail.quotes.find((item) => item.bookmaker_key === bookmakers[game.game_id])
          ?? latestQuote(detail.quotes) : undefined;
        const gameintel = matches.get(game.game_id);
        const picks = comparisons(gameintel, detail, quote);
        const probabilities = comparisonProbabilities(gameintel, detail, quote, intel.status === "loading", !state || state.status === "loading");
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
              <ContestHeading game={game} gameintel={gameintel} />
            </h3>
            <div role="group" aria-label="Game actions" className="ml-auto flex shrink-0 gap-2">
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
              <Link className={iconButton} to={`/gameplan?team=${encodeURIComponent(game.home_team)}`}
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
          {orderedGames.undecided.has(game.game_id) && <p className="text-sm text-muted">Two or more picks undecided in a comparison.</p>}
          {!isCardOpen && <div className="mt-3 grid gap-2 sm:grid-cols-2" role="group" aria-label="Compact odds comparisons">
            <CompactAgreement title="Moneyline" picks={picks.moneyline} home={gameintel?.home_team ?? game.home_team}
              away={gameintel?.away_team ?? game.away_team} statuses={nodeStatuses} probabilities={probabilities.moneyline}
              homeColors={gameintel?.home_colors} awayColors={gameintel?.away_colors} animate={animateAgreement} />
            <CompactAgreement title="Spread" picks={picks.spread} home={gameintel?.home_team ?? game.home_team}
              away={gameintel?.away_team ?? game.away_team} statuses={nodeStatuses} probabilities={probabilities.spread}
              homeColors={gameintel?.home_colors} awayColors={gameintel?.away_colors} animate={animateAgreement} />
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
                homeColors={gameintel?.home_colors} awayColors={gameintel?.away_colors} probabilities={probabilities.moneyline} animate={animateAgreement} />
              <Agreement title="Spread" picks={picks.spread} home={gameintel?.home_team ?? game.home_team} away={gameintel?.away_team ?? game.away_team} values={spreadValues}
                homeColors={gameintel?.home_colors} awayColors={gameintel?.away_colors} probabilities={probabilities.spread} animate={animateAgreement} />
            </div>
          </div>
          <div id={id} hidden={!isOpen}>{isOpen && (detail ? <>
            <Analysis game={game} detail={detail} gameintel={gameintel} afterCutoff={afterCutoff} />
            <OddsHistory gameId={game.game_id} intel={gameintel} detail={detail} quote={quote} request={request} />
          </> : <p role="status" className="text-sm">{state?.status === "error" ? "Analysis unavailable. Retry above." : "Loading game analysis…"}</p>)}</div>
          </div>
        </article>;
      })}</section>)}
    </div>
    {filteredGames.length > 0 && <div className="flex items-center gap-3">
      <button className={button} disabled={currentPage === 0} onClick={() => { setExpanded(null); setPage(currentPage - 1); }}>Previous games</button>
      <span className="text-sm">Games {currentPage * PAGE_SIZE + 1}–{Math.min((currentPage + 1) * PAGE_SIZE, filteredGames.length)} of {filteredGames.length}</span>
      <button className={button} disabled={(currentPage + 1) * PAGE_SIZE >= filteredGames.length} onClick={() => { setExpanded(null); setPage(currentPage + 1); }}>Next games</button>
    </div>}
    {games && games.length > 0 && <section aria-label="Gametime notes" className="border-t border-line pt-4 text-xs text-muted">
      <p>GI = Gameintel · MI = Market Intelligence · BM = bookmaker</p>
      <p>TRUEUP includes games from both statuses without a unique GI match or a usable GI Moneyline or Spread pick. A spread pick requires the selected bookmaker’s line; changing books can change the tab. Games waiting on analysis or a failed analysis are not moved based on missing spread data. If GI cannot be loaded, availability is unknown.</p>
      <p>Edges connect agreeing sides; spread models use the selected bookmaker’s line and BM indicates its favorite. Pushes and ties are undecided.</p>
      <p>Bars: away, home, then push. Tiny segments may not fit a label. In GI spread, the neutral segment is the selected side’s inferred not-cover probability, including any push; its cover probability is blended. BM spread probabilities are no-vig conditional on no push. MI is a current unvalidated research estimate; GI is experimental and its name match is unverified.</p>
    </section>}
  </>;
}
