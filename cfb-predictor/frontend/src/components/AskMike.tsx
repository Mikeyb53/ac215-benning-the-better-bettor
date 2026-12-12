import { useEffect, useRef, useState, type FormEvent } from "react";
import { SubscriberAccessError, subscriberRequest, type UpcomingGame } from "../subscriberApi";
import { useSubscriberSession } from "../useSubscriberSession";
import { ErrorBanner } from "./Notices";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { loadGamedayFeed } from "../gamedayFeed";
import { createPortal } from "react-dom";

type Citation = {
  document_id: string; source_url: string; title: string; supporting_excerpt: string;
  player_name: string; warnings: string[];
};
type Answer = {
  answer: string; insufficient_evidence: boolean; citations: Citation[]; notice: string; game_id: string;
};
type Exchange = { question: string; response: Comparison };
type Comparison = {
  game_id: string; analysis: string; coach: string | null; injuries: Answer;
  sources: {
    gameintel_match: { home: string; away: string; start_date: string } | null;
    gameintel_projection: { predicted_score: Record<string, number> } | null;
    liwei_forecast: { prediction?: { home_points: number; away_points: number } };
    liwei_as_of: string;
    pavlos_bookmaker_quote: { bookmaker_key: string; bookmaker_title?: string; snapshot_timestamp: string;
      home_spread: number | null; away_spread: number | null; home_h2h_price: number | null; away_h2h_price: number | null } | null;
  };
};
const button = "rounded-lg bg-crimson px-4 py-2 font-semibold text-on-crimson hover:bg-crimson-dark disabled:opacity-50";

function isAnswer(value: unknown, gameId: string): value is Answer {
  if (!value || typeof value !== "object") return false;
  const answer = value as Record<string, unknown>;
  return answer.game_id === gameId && typeof answer.answer === "string" && typeof answer.notice === "string"
    && typeof answer.insufficient_evidence === "boolean" && Array.isArray(answer.citations)
    && (answer.insufficient_evidence || answer.citations.length > 0)
    && answer.citations.every((item: unknown) => {
      if (!item || typeof item !== "object") return false;
      const citation = item as Record<string, unknown>;
      if (!["document_id", "title", "source_url", "supporting_excerpt", "player_name"]
        .every((key) => typeof citation[key] === "string")
        || !Array.isArray(citation.warnings) || !citation.warnings.every((warning) => typeof warning === "string")) return false;
      try {
        const source = new URL(String(citation.source_url));
        return source.protocol === "https:" && !source.username && !source.password
          && ["collegefootballnews.com", "www.collegefootballnews.com"].includes(source.hostname);
      } catch { return false; }
    });
}

function isComparison(value: unknown, gameId: string): value is Comparison {
  if (!value || typeof value !== "object") return false;
  const result = value as Record<string, unknown>;
  if (result.game_id !== gameId || typeof result.analysis !== "string"
      || !(result.coach === null || typeof result.coach === "string")
      || !isAnswer(result.injuries, gameId) || !result.sources || typeof result.sources !== "object") return false;
  const sources = result.sources as Record<string, unknown>;
  if (!sources.liwei_forecast || typeof sources.liwei_forecast !== "object" || typeof sources.liwei_as_of !== "string") return false;
  const forecast = sources.liwei_forecast as Record<string, unknown>;
  if (forecast.prediction != null) {
    if (typeof forecast.prediction !== "object") return false;
    const prediction = forecast.prediction as Record<string, unknown>;
    if (typeof prediction.home_points !== "number" || typeof prediction.away_points !== "number") return false;
  }
  if (sources.gameintel_match !== null) {
    if (!sources.gameintel_match || typeof sources.gameintel_match !== "object") return false;
    const match = sources.gameintel_match as Record<string, unknown>;
    if (typeof match.home !== "string" || typeof match.away !== "string" || typeof match.start_date !== "string") return false;
  }
  if (sources.gameintel_projection !== null) {
    if (!sources.gameintel_projection || typeof sources.gameintel_projection !== "object"
        || !("predicted_score" in sources.gameintel_projection)
        || !sources.gameintel_projection.predicted_score || typeof sources.gameintel_projection.predicted_score !== "object") return false;
  }
  if (sources.pavlos_bookmaker_quote !== null) {
    if (!sources.pavlos_bookmaker_quote || typeof sources.pavlos_bookmaker_quote !== "object") return false;
    const quote = sources.pavlos_bookmaker_quote as Record<string, unknown>;
    if (typeof quote.bookmaker_key !== "string" || typeof quote.snapshot_timestamp !== "string"
        || !["home_spread", "away_spread", "home_h2h_price", "away_h2h_price"]
          .every((field) => quote[field] === null || typeof quote[field] === "number")) return false;
  }
  return true;
}

export function AskMike({ game, bookmakerKey, bookmakerStatus = "ready", disclaimerTarget }: {
  game: UpcomingGame; bookmakerKey?: string; bookmakerStatus?: "loading" | "error" | "ready";
  disclaimerTarget?: HTMLElement | null;
}) {
  const { session, signOut } = useSubscriberSession();
  const [question, setQuestion] = useState("");
  const [exchanges, setExchanges] = useState<Exchange[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), []);
  useEffect(() => {
    controller.current?.abort();
    setBusy(false);
  }, [bookmakerKey]);

  async function ask(event: FormEvent) {
    event.preventDefault();
    if (!session || !question.trim() || busy || bookmakerStatus !== "ready") return;
    const active = new AbortController();
    controller.current = active;
    setBusy(true);
    setError("");
    const submitted = question.trim();
    try {
      const response: unknown = await subscriberRequest<unknown>(session.credential, "coach-analysis", {
        game_id: game.game_id, question: submitted,
        ...(bookmakerKey ? { bookmaker_key: bookmakerKey } : {}),
        history: exchanges.slice(-3).flatMap((exchange) => [
          { role: "user", content: exchange.question },
          { role: "assistant", content: exchange.response.analysis.slice(0, 1500) },
        ]),
      }, active.signal);
      if (active.signal.aborted) return;
      if (!isComparison(response, game.game_id)) throw new Error("askDilzafer returned an invalid comparison or citation.");
      setExchanges((current) => [...current.slice(-9), { question: submitted, response }]);
      setQuestion("");
    } catch (failure) {
      if (active.signal.aborted) return;
      if (failure instanceof SubscriberAccessError) signOut();
      setError(failure instanceof Error ? failure.message : "askDilzafer could not answer. Please retry.");
    } finally {
      if (!active.signal.aborted) setBusy(false);
    }
  }

  const disclaimer = <>
    <p>Educational analysis, not a wager recommendation. GameIntel matching is unverified and its coach may use a different quote.
      Injury reports are not verified medical facts, and forecasts do not numerically incorporate news.
      Up to 20 questions per subscriber per hour; each uses paid model calls. Chat is not saved.</p>
    {exchanges.map((exchange, index) => <div key={index} className="mt-2">
      {exchange.response.injuries.insufficient_evidence && <p>Answer {index + 1}: Insufficient cited player-news evidence.</p>}
      <p>Answer {index + 1}: {exchange.response.injuries.notice}</p>
      {exchange.response.injuries.citations.map((citation, citationIndex) => <p key={`${citation.document_id}-${citationIndex}`}>
        [{citationIndex + 1}] {citation.player_name}: {citation.warnings.join(", ").replaceAll("_", " ")}
      </p>)}
    </div>)}
  </>;

  return <section aria-label={`askDilzafer for ${game.away_team} at ${game.home_team}`}
    className="mt-4 flex min-w-0 flex-col gap-4 rounded-2xl border border-line bg-panel p-5">
    <form onSubmit={ask} className="grid gap-3">
      <label className="sr-only" htmlFor={`ask-dilzafer-${game.game_id}`}>Ask Dilzafer</label>
      <textarea id={`ask-dilzafer-${game.game_id}`} maxLength={600} rows={2}
        placeholder="Who will be the winner in this contest?"
        className="w-full rounded-lg border border-field bg-card p-3 text-ink placeholder:text-muted"
        value={question} onChange={(event) => setQuestion(event.target.value)} disabled={busy || !session} />
      <div className="flex flex-wrap items-center gap-3">
        <button className={button} disabled={busy || !question.trim() || !session || bookmakerStatus !== "ready"} type="submit">Ask Dilzafer</button>
        <button className="rounded-lg border border-field px-4 py-2 text-sm" disabled={busy || !exchanges.length}
          type="button" onClick={() => setExchanges([])}>Clear chat</button>
      </div>
    </form>
    {bookmakerStatus !== "ready" && <p role="status" className="text-sm text-muted">
      {bookmakerStatus === "loading" ? "Loading the selected bookmaker…" : "Game analysis is unavailable. Retry above before asking Dilzafer."}
    </p>}
    {error && <ErrorBanner message={error} />}
    {busy && <p role="status" className="text-sm text-muted">Dilzafer is checking projections and player news…</p>}
    <div role="log" aria-label="askDilzafer conversation" className="grid gap-4">
      {exchanges.map((exchange, index) => <div key={index} className="grid gap-2 break-words">
        <p className="font-semibold">You: {exchange.question}</p>
        <div className="coach min-w-0 overflow-x-auto text-sm"><Markdown remarkPlugins={[remarkGfm]}>{exchange.response.analysis}</Markdown></div>
        {!!exchange.response.injuries.citations.length && <ul aria-label="Answer citations" className="grid gap-2 text-sm">
          {exchange.response.injuries.citations.map((citation, citationIndex) => <li key={`${citation.document_id}-${citationIndex}`}>
            <a className="text-crimson underline" href={citation.source_url} rel="noopener noreferrer">
              [{citationIndex + 1}] {citation.player_name} · {citation.title}
            </a>
            <blockquote className="border-l-2 border-field pl-3">{citation.supporting_excerpt}</blockquote>
          </li>)}
        </ul>}
        <details className="text-sm text-muted">
          <summary>Sources and projections</summary>
          {exchange.response.sources.gameintel_match
            ? <p>Unverified GameIntel match: {exchange.response.sources.gameintel_match.away} at {exchange.response.sources.gameintel_match.home}.</p>
            : <p>No unique GameIntel match; coach and Mike projection unavailable.</p>}
          {exchange.response.sources.gameintel_match && exchange.response.sources.gameintel_projection && <p>
            Mike projection (GameIntel orientation): {exchange.response.sources.gameintel_match.away}{" "}
            {exchange.response.sources.gameintel_projection.predicted_score[exchange.response.sources.gameintel_match.away] ?? "unavailable"} /{" "}
            {exchange.response.sources.gameintel_match.home}{" "}
            {exchange.response.sources.gameintel_projection.predicted_score[exchange.response.sources.gameintel_match.home] ?? "unavailable"}.
          </p>}
          <p>Liwei projection: {exchange.response.sources.liwei_forecast.prediction
            ? `${exchange.response.sources.liwei_forecast.prediction.away_points} away / ${exchange.response.sources.liwei_forecast.prediction.home_points} home`
            : "unavailable"} · as of {exchange.response.sources.liwei_as_of}</p>
          <p>Pavlos quote: {exchange.response.sources.pavlos_bookmaker_quote
            ? `${exchange.response.sources.pavlos_bookmaker_quote.bookmaker_title || exchange.response.sources.pavlos_bookmaker_quote.bookmaker_key} · ${exchange.response.sources.pavlos_bookmaker_quote.snapshot_timestamp} · spread away ${exchange.response.sources.pavlos_bookmaker_quote.away_spread ?? "unavailable"} / home ${exchange.response.sources.pavlos_bookmaker_quote.home_spread ?? "unavailable"} · moneyline away ${exchange.response.sources.pavlos_bookmaker_quote.away_h2h_price ?? "unavailable"} / home ${exchange.response.sources.pavlos_bookmaker_quote.home_h2h_price ?? "unavailable"}`
            : "unavailable"}</p>
          {exchange.response.coach ? <details><summary>GameIntel betting coach</summary><div className="coach min-w-0 overflow-x-auto"><Markdown remarkPlugins={[remarkGfm]}>{exchange.response.coach}</Markdown></div></details>
            : <p>GameIntel coach unavailable for this matchup.</p>}
          <p>Player news: {exchange.response.injuries.answer}</p>
        </details>
      </div>)}
    </div>
    {disclaimerTarget === undefined ? <details aria-label="askDilzafer disclaimer" className="border-t border-line pt-3 text-xs text-muted">
      <summary className="cursor-pointer font-semibold">Disclaimer</summary>
      {disclaimer}
    </details> : disclaimerTarget && createPortal(<div className="mt-3" aria-label="askDilzafer disclaimer">{disclaimer}</div>, disclaimerTarget)}
  </section>;
}

export function UpcomingAskMike({ disclaimerTarget }: { disclaimerTarget?: HTMLElement | null }) {
  const { session } = useSubscriberSession();
  return session ? <UpcomingAskMikeContent key={session.subscriber_id} disclaimerTarget={disclaimerTarget} /> : null;
}

function UpcomingAskMikeContent({ disclaimerTarget }: { disclaimerTarget?: HTMLElement | null }) {
  const { session, signOut } = useSubscriberSession();
  const [games, setGames] = useState<UpcomingGame[]>([]);
  const [selected, setSelected] = useState("");
  const [error, setError] = useState("");
  const [loaded, setLoaded] = useState(false);
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    if (!session) return;
    const controller = new AbortController();
    setLoaded(false);
    setError("");
    loadGamedayFeed(<T,>(path: string) => subscriberRequest<T>(session.credential, path, undefined, controller.signal))
      .then((items) => {
        if (controller.signal.aborted) return;
        const upcoming = items.filter((game) =>
          Date.parse(game.display_commence_time || game.commence_time) > Date.now());
        setGames(upcoming);
        setSelected((value) => upcoming.some((game) => game.game_id === value) ? value : "");
        setLoaded(true);
      }).catch((failure) => {
        if (controller.signal.aborted) return;
        if (failure instanceof SubscriberAccessError) signOut();
        setError(failure instanceof Error ? failure.message : "Upcoming games could not load.");
      });
    return () => controller.abort();
  }, [session, signOut, retry]);
  const game = games.find((game) => game.game_id === selected);
  if (!session) return null;
  return <section aria-label="askDilzafer upcoming games" className="min-w-0 rounded-2xl border border-line bg-card p-5">
      {error && <ErrorBanner message={error} onRetry={() => setRetry((value) => value + 1)} />}
      {!loaded && !error && <p role="status">Loading upcoming games…</p>}
      {loaded && !games.length && <p className="mt-2 text-sm text-muted">No upcoming games in the current slate.</p>}
      {loaded && !!games.length && <label className="mt-3 grid gap-1 text-sm">
        Upcoming matchup
        <select className="w-full min-w-0 rounded-lg border border-field bg-card p-2" value={selected}
          onChange={(event) => setSelected(event.target.value)}>
          <option value="">Choose an upcoming game</option>
          {games.map((game) => <option key={game.game_id} value={game.game_id}>{game.away_team} at {game.home_team}</option>)}
        </select>
      </label>}
      {game && <AskMike key={`${session.subscriber_id}-${game.game_id}`} game={game} disclaimerTarget={disclaimerTarget} />}
  </section>;
}
