import { useEffect, useId, useMemo, useState } from "react";
import { comparisonProbabilities, outcomes, type NodeProbability } from "../comparisonProbabilities";
import { comparisons, spreadCoverSide, type Side } from "../gametimeComparison";
import { localDay, localTime } from "../localKickoff";
import {
  SubscriberAccessError, SubscriberRequestError, subscriberRequest, type GamedayDetail, type Plan, type Quote, type SavedProbability, type ScenarioRow,
} from "../subscriberApi";
import { useSubscriberSession } from "../useSubscriberSession";
import { Agreement, CompactAgreement } from "./Agreement";
import { ContestHeading } from "./ContestHeading";
import { matchTeamColors, type TeamColors } from "../teamColors";

type QuoteState = { status: "loading" } | { status: "unavailable" } | { status: "error"; message: string } |
  { status: "ready"; quotes: Quote[] };
type Choice = { id: string; quote: Quote; source: "Current" | "Saved" };

function finite(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function savedProbability(value: SavedProbability | null | undefined): NodeProbability {
  if (!value) return { kind: "unavailable" };
  if (value.kind === "outcomes") {
    const checked = outcomes(value.values);
    return checked.kind === "outcomes" ? { ...checked, conditionalOnNoPush: value.conditionalOnNoPush } : checked;
  }
  return (value.side === "home" || value.side === "away") && finite(value.probability)
    && value.probability >= 0 && value.probability <= 1 ? value : { kind: "unavailable" };
}

function score(row: ScenarioRow) {
  const result = row.result_provenance;
  const status = row.result_identity_method === "exact_source_ids" ? result?.mapping_status
    : row.result_identity_method === "composite_teams_and_date_within_one_day" ? result?.identity_mapping_status : null;
  if (!["exact", "reconciled"].includes(status ?? "")
      || result?.completed !== true || !finite(result.away_score) || !finite(result.home_score)
      || result.away_score < 0 || result.home_score < 0) return null;
  return { away: result.away_score, home: result.home_score };
}

function quoteTime(quote: Quote) {
  return typeof quote.snapshot_timestamp === "string" ? Date.parse(quote.snapshot_timestamp) : NaN;
}

function quoteDate(quote: Quote) {
  const timestamp = quoteTime(quote);
  return Number.isFinite(timestamp) ? new Date(timestamp).toLocaleString() : "time unavailable";
}

function snapshotDate(value: string) {
  const timestamp = Date.parse(value);
  return Number.isFinite(timestamp) ? new Date(timestamp).toLocaleString() : "time unavailable";
}

function net(value: string | null | undefined) {
  if (value == null) return "Not settled";
  const amount = typeof value === "string" && value.trim() !== "" ? Number(value) : NaN;
  return Number.isFinite(amount) ? `$${amount.toFixed(2)}` : "Unavailable (invalid amount)";
}

function pair(away: number, home: number) {
  return `${away.toFixed(1)} / ${home.toFixed(1)}`;
}

function spread(away: number, home: number) {
  const format = (n: number) => `${n > 0 ? "+" : ""}${(Object.is(n, -0) ? 0 : n).toFixed(1)}`;
  return [format(home - away) + " / " + format(away - home), `Total: ${(home + away).toFixed(1)}`];
}

function number(value: number | null | undefined, signed = false) {
  return finite(value) ? `${signed && value > 0 ? "+" : ""}${value}` : "—";
}

function selections(rows: ScenarioRow[], current: Quote[]): Choice[] {
  const live = current.map((quote) => ({ id: `current-${quote.bookmaker_key}`, quote, source: "Current" as const }));
  const frozen = new Map<string, Choice>();
  for (const row of rows) {
    const quote = row.quote;
    const id = `saved-${quote.bookmaker_key}-${quote.snapshot_id ?? quote.snapshot_timestamp}`;
    if (!frozen.has(id)) frozen.set(id, { id, quote, source: "Saved" });
  }
  const latest = (a: Choice, b: Choice) => (Number.isFinite(quoteTime(b.quote)) ? quoteTime(b.quote) : -Infinity)
    - (Number.isFinite(quoteTime(a.quote)) ? quoteTime(a.quote) : -Infinity);
  return [...live.sort(latest), ...[...frozen.values()].sort(latest)];
}

export function GamehutResults({ plan, search = "", teamColors }: { plan: Plan; search?: string; teamColors?: TeamColors }) {
  const { session, signOut } = useSubscriberSession();
  const instanceId = useId();
  const contests = useMemo(() => Object.entries(plan.payload.contests), [plan]);
  const [states, setStates] = useState<Record<string, QuoteState>>({});
  const [chosen, setChosen] = useState<Record<string, string>>({});
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const [animate, setAnimate] = useState(true);

  useEffect(() => {
    if (!session) return;
    const credential = session.credential;
    const controller = new AbortController();
    let active = true;
    let index = 0;
    setStates({});
    setChosen({});
    async function worker() {
      while (active && index < contests.length) {
        const [id, { game }] = contests[index++];
        if (!game.game_id || !["exact", "reconciled"].includes(game.mapping_status ?? "")) {
          setStates((all) => ({ ...all, [id]: { status: "error", message: "No verified current game identifier." } }));
          continue;
        }
        setStates((all) => ({ ...all, [id]: { status: "loading" } }));
        try {
          const detail = await subscriberRequest<GamedayDetail>(credential, `gameday/games/${encodeURIComponent(game.game_id)}`, undefined, controller.signal);
          if (detail.game?.canonical_contest_id !== id || !["exact", "reconciled"].includes(detail.game.mapping_status ?? "")) {
            throw new Error("Current game identity does not match the saved contest.");
          }
          if (!Array.isArray(detail.quotes) || detail.quotes.some((quote) => !quote
              || typeof quote.bookmaker_key !== "string" || !quote.bookmaker_key.trim()
              || !Number.isFinite(quoteTime(quote)))
              || new Set(detail.quotes.map((quote) => quote.bookmaker_key)).size !== detail.quotes.length) {
            throw new Error("Current bookmaker quotes have invalid timestamps or identities.");
          }
          if (active) setStates((all) => ({ ...all, [id]: { status: "ready", quotes: detail.quotes } }));
        } catch (error) {
          if (!active || (error instanceof DOMException && error.name === "AbortError")) continue;
          if (error instanceof SubscriberRequestError && (error.status === 404 || error.status === 503)) {
            if (error.status === 503) console.warn("Gamehut current quote lookup unavailable:", error.message);
            setStates((all) => ({ ...all, [id]: { status: "unavailable" } }));
            continue;
          }
          if (error instanceof SubscriberAccessError) signOut();
          setStates((all) => ({ ...all, [id]: { status: "error", message: error instanceof Error ? error.message : "Current quotes unavailable." } }));
        }
      }
    }
    for (let i = 0; i < Math.min(2, contests.length); i++) void worker();
    return () => { active = false; controller.abort(); };
  }, [contests, session, signOut]);

  const query = search.trim().toLocaleLowerCase();
  const visible = contests.filter(([, { game }]) =>
    game.home_team.toLocaleLowerCase().includes(query) || game.away_team.toLocaleLowerCase().includes(query))
    .sort((a, b) => {
      const timeA = Date.parse(a[1].game.commence_time);
      const timeB = Date.parse(b[1].game.commence_time);
      return (Number.isFinite(timeA) ? timeA : Infinity) - (Number.isFinite(timeB) ? timeB : Infinity);
    });
  const groups = new Map<string, typeof visible>();
  for (const contest of visible) {
    const day = localDay(contest[1].game.commence_time);
    groups.set(day, [...(groups.get(day) ?? []), contest]);
  }
  return <>
    {query && visible.length === 0 && <p>No teams match your search in this saved plan.</p>}
    {visible.length > 0 && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={animate}
      onChange={(event) => setAnimate(event.target.checked)} />Animate agreement</label>}
    <div className="grid items-start gap-4">
    {[...groups].map(([day, games]) => <section key={day} className="grid gap-4">
    <h3 className="m-0 text-xl font-bold">{day}</h3>
    {games.map(([id, contest]) => {
      const { game, projection, comparison_snapshot: snapshot } = contest;
      const awayColors = teamColors && matchTeamColors(game.away_team, teamColors);
      const homeColors = teamColors && matchTeamColors(game.home_team, teamColors);
      const rows = plan.payload.rows.filter((row) => row.canonical_contest_id === id);
      const state = states[id];
      const options = selections(rows, state?.status === "ready" ? state.quotes : []);
      const choice = options.find((item) => item.id === chosen[id]) ?? options[0];
      const mikePrediction = snapshot?.gi?.prediction;
      const mikeMargin = mikePrediction && finite(mikePrediction.home_points) && finite(mikePrediction.away_points)
        ? mikePrediction.home_points - mikePrediction.away_points : null;
      const researchPrediction = snapshot?.mi?.prediction;
      const forecast = researchPrediction ?? projection?.forecast;
      const prediction = forecast && finite(forecast.home_points) && finite(forecast.away_points)
        ? { ...forecast, home_margin: forecast.home_points - forecast.away_points } : null;
      const detail: GamedayDetail | undefined = prediction ? {
        game, as_of: "", forecast: { status: "available", prediction }, quotes: [], warnings: [],
      } : undefined;
      const picks = comparisons(undefined, detail, choice?.quote);
      picks.moneyline.GI = spreadCoverSide(mikeMargin, 0);
      picks.spread.GI = spreadCoverSide(mikeMargin, choice?.quote.home_spread);
      const finals = rows.map(score).filter((value) => value !== null);
      const conflictingFinals = finals.some((value) => value.away !== finals[0].away || value.home !== finals[0].home);
      const final = conflictingFinals ? null : finals[0] ?? null;
      const winner: Side | null = final && final.home !== final.away ? (final.home > final.away ? "home" : "away") : null;
      const resultLabel = final ? (winner ? undefined : "Tie") : "Unavailable";
      const mlResult = { pick: winner, values: [final ? pair(final.away, final.home) : "Final unavailable"], label: resultLabel };
      const quote = choice?.quote;
      const cover = final ? spreadCoverSide(final.home - final.away, quote?.home_spread) : null;
      const spreadLabel = !final ? "Unavailable" : !finite(quote?.home_spread) ? "Line unavailable" : cover ? undefined : "Push";
      const spreadResult = { pick: cover, values: final ? spread(final.away, final.home) : ["Final unavailable"], label: spreadLabel };
      const probabilities = comparisonProbabilities(undefined, undefined, quote, false, false);
      const savedRow = quote && rows.find((row) => row.quote.bookmaker_key === quote.bookmaker_key
        && row.quote.snapshot_timestamp === quote.snapshot_timestamp
        && row.quote.snapshot_id === quote.snapshot_id);
      const savedMoneyline = researchPrediction && snapshot?.mi?.moneyline;
      const savedSpread = researchPrediction && savedRow && snapshot?.mi?.spread?.[savedRow.key];
      probabilities.moneyline.GI = savedProbability(mikeMargin !== null ? snapshot?.gi?.moneyline : null);
      probabilities.spread.GI = savedProbability(mikeMargin !== null && savedRow ? snapshot?.gi?.spread?.[savedRow.key] : null);
      probabilities.moneyline.MI = savedMoneyline?.kind === "outcomes" ? outcomes(savedMoneyline.values) : { kind: "unavailable" };
      probabilities.spread.MI = savedSpread?.kind === "outcomes" ? outcomes(savedSpread.values) : { kind: "unavailable" };
      const isOpen = open[id] ?? false;
      const cardId = `gamehut-card-details-${instanceId}-${encodeURIComponent(id)}`;
      return <article key={id} className="rounded-2xl border border-line bg-card p-5 shadow-sm" aria-label={`${game.away_team} at ${game.home_team}`}>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <h4 className="m-0 flex min-w-0 flex-1 flex-wrap items-center gap-2 text-lg font-bold"><ContestHeading game={game} awayColors={awayColors} homeColors={homeColors} /></h4>
          <button type="button" className="flex h-10 w-10 items-center justify-center rounded-lg border border-field text-ink hover:bg-field focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-crimson"
            aria-label={`${isOpen ? "Collapse" : "Expand"} ${game.away_team} at ${game.home_team}`}
            title={isOpen ? "Collapse game" : "Expand game"} aria-expanded={isOpen} aria-controls={cardId}
            onClick={() => setOpen((all) => ({ ...all, [id]: !isOpen }))}>
            <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d={isOpen ? "M6 15l6-6 6 6" : "M6 9l6 6 6-6"} />
            </svg>
          </button>
        </div>
        <p className="mt-1 text-sm text-muted">Kickoff: <time dateTime={game.commence_time}>{localTime(game.commence_time)}</time></p>
        <p className="text-xs text-muted">{researchPrediction
          ? `Liwei comparison: saved research projection${snapshot?.mi_as_of ? ` as of ${snapshotDate(snapshot.mi_as_of)}` : ""}.`
          : "Liwei comparison: saved paper-plan projection."}</p>
        {!isOpen && <div className="mt-3 grid gap-2 sm:grid-cols-2" role="group" aria-label="Compact odds comparisons">
          <CompactAgreement title="Moneyline" picks={picks.moneyline} home={game.home_team} away={game.away_team}
            statuses={{}} probabilities={probabilities.moneyline} result={mlResult} animate={animate} awayColors={awayColors} homeColors={homeColors} hideGi={mikeMargin === null} hideUnavailable />
          <CompactAgreement title="Spread" picks={picks.spread} home={game.home_team} away={game.away_team}
            statuses={{}} probabilities={probabilities.spread} result={spreadResult} animate={animate} awayColors={awayColors} homeColors={homeColors} hideGi={mikeMargin === null} hideUnavailable />
        </div>}
        {conflictingFinals && <p className="text-sm text-warn">Conflicting verified final scores; Raima is unavailable.</p>}
        {state?.status === "loading" && <p role="status" className="text-sm text-muted">Loading current bookmaker quotes…</p>}
        <div id={cardId} hidden={!isOpen}>
        {isOpen && <>
        {options.length > 0 && <label className="block text-sm">Comparison bookmakers
          <select className="ml-2 rounded border border-field bg-card p-1" value={choice?.id ?? ""}
            onChange={(event) => setChosen((all) => ({ ...all, [id]: event.target.value }))}>
            {options.map((option) => <option key={option.id} value={option.id}>
              {option.source}: {option.quote.bookmaker_title || option.quote.bookmaker_key} · {quoteDate(option.quote)}
            </option>)}
          </select>
        </label>}
        <div className="mt-2 grid gap-2 md:grid-cols-2">
          <Agreement title="Moneyline" picks={picks.moneyline} home={game.home_team} away={game.away_team} hideGi={mikeMargin === null} hideUnavailable result={mlResult}
            probabilities={probabilities.moneyline} animate={animate} awayColors={awayColors} homeColors={homeColors}
            values={{ GI: [mikePrediction && mikeMargin !== null ? pair(mikePrediction.away_points, mikePrediction.home_points) : "Not saved"], MI: [prediction ? pair(prediction.away_points, prediction.home_points) : "Not saved"],
              BM: [quote ? `${number(quote.away_h2h_price, true)} / ${number(quote.home_h2h_price, true)}` : "Unavailable"] }} />
          <Agreement title="Spread" picks={picks.spread} home={game.home_team} away={game.away_team} hideGi={mikeMargin === null} hideUnavailable result={spreadResult}
            probabilities={probabilities.spread} animate={animate} awayColors={awayColors} homeColors={homeColors}
            values={{ GI: mikePrediction && mikeMargin !== null ? spread(mikePrediction.away_points, mikePrediction.home_points) : ["Not saved"], MI: prediction ? spread(prediction.away_points, prediction.home_points) : ["Not saved"],
              BM: quote ? [`${number(quote.away_spread, true)} (${number(quote.away_spread_price, true)}) /`,
                `${number(quote.home_spread, true)} (${number(quote.home_spread_price, true)})`] : ["Unavailable"] }} />
        </div>
        <div className="mt-4 border-t border-line pt-3">
          <div className="overflow-x-auto">
            <table className="mt-2 w-full text-left text-sm">
              <caption className="text-left font-semibold">Saved paper results · frozen quotes</caption>
              <thead><tr className="border-b border-line">
                <th scope="col" className="p-2">Market</th>
                <th scope="col" className="p-2">Selection</th>
                <th scope="col" className="p-2">Bookmaker</th>
                <th scope="col" className="p-2">Line</th>
                <th scope="col" className="p-2">Odds</th>
                <th scope="col" className="p-2">Result</th>
                <th scope="col" className="p-2">Net</th>
              </tr></thead>
              <tbody>
                {[...rows].sort((a, b) => {
                  const rank = (market: string) => market === "moneyline" ? 0 : market === "spread" ? 1 : 2;
                  return rank(a.market) - rank(b.market);
                }).map((row) => {
                  const side = row.wager_pick ?? row.model_pick;
                  return <tr key={`${row.key}-${row.wager_pick ?? "model"}`} className="border-b border-line">
                    <th scope="row" className="p-2">{row.market === "moneyline" ? "Moneyline" : row.market === "spread" ? "Spread" : row.market}</th>
                    <td className="p-2">{side ? game[`${side}_team`] : "No paper pick"}{!row.wager_pick && side && <span className="block text-xs text-muted">Model pick</span>}</td>
                    <td className="p-2">{row.quote.bookmaker_title || row.quote.bookmaker_key}</td>
                    <td className="p-2">{row.market === "spread" && side ? number(row.quote[`${side}_spread`], true) : "—"}</td>
                    <td className="p-2">{number(row.wager_price ?? row.model_price, true)}</td>
                    <td className="p-2">{row.wager_pick ? row.wager_actual ?? "unavailable" : row.model_actual ?? "unavailable"}
                      {row.actual_availability_reason && <span className="block text-xs text-muted">{row.actual_availability_reason}</span>}</td>
                    <td className="p-2">{net(row.wager_pick ? row.wager_net : row.model_net)}</td>
                  </tr>;
                })}
              </tbody>
            </table>
          </div>
          {rows.length === 0 && <p className="text-sm text-muted">No saved paper scenarios for this game.</p>}
        </div>
        </>}
        </div>
      </article>;
    })}
    </section>)}
    </div>
    {visible.some(([id]) => states[id]?.status === "error") && <section aria-label={`Current quote issues for ${plan.name}`} className="text-xs text-warn">
      {visible.map(([id, { game }]) => {
        const state = states[id];
        return state?.status === "error" && <p key={id}>{game.away_team} at {game.home_team}: Current quotes unavailable: {state.message} Saved quotes remain available.</p>;
      })}
    </section>}
  </>;
}
