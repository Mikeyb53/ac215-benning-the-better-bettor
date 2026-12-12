import { useEffect, useState } from "react";
import type { Game } from "../api";
import { gametimeGiSpreadProbability } from "../comparisonProbabilities";
import type { GamedayDetail, Quote } from "../subscriberApi";

type Page = { items: Quote[]; as_of: string; next_offset: number | null; truncated: boolean };
type State = { status: "loading" } | { status: "error"; message: string } |
  { status: "ready"; items: Quote[]; asOf: string; nextOffset: number | null; truncated: boolean };
type Series = { label: string; points: { x: number; y: number }[] };
type Reference = { label: string; value: number; color: string; dashed: string };

function validProbability(value: number | null | undefined): value is number {
  return typeof value === "number" && Number.isFinite(value) && value >= 0 && value <= 1;
}

function references(intel: Game | undefined, detail: GamedayDetail, quote: Quote | undefined, giModelWeight: number | undefined) {
  const moneyline: Reference[] = [];
  const spread: Reference[] = [];
  const add = (target: Reference[], label: string, value: number | null | undefined, color: string, dashed: string) => {
    if (validProbability(value)) target.push({ label, value: value * 100, color, dashed });
  };
  const giHome = intel?.betting_analysis?.model_home_win_prob;
  add(moneyline, "Mike home", giHome, "var(--color-ink)", "5 2");
  if (validProbability(giHome)) add(moneyline, "Mike away", 1 - giHome, "var(--color-ink)", "2 2");
  const mi = detail.forecast.research_probability?.moneyline;
  add(moneyline, "Liwei home", mi?.home, "var(--chart-series-1)", "5 2");
  add(moneyline, "Liwei away", mi?.away, "var(--chart-series-1)", "2 2");
  const giSpread = gametimeGiSpreadProbability(intel, quote, giModelWeight);
  if (giSpread.kind === "partial") {
    add(spread, `Mike ${giSpread.side} (blended)`, giSpread.probability, "var(--color-ink)", "5 2");
  }
  add(spread, "Liwei home", quote?.research_cover_probability?.home, "var(--chart-series-1)", "5 2");
  add(spread, "Liwei away", quote?.research_cover_probability?.away, "var(--chart-series-1)", "2 2");
  return { moneyline, spread };
}

function probability(price: number | null | undefined): number | null {
  if (typeof price !== "number" || !Number.isInteger(price) || Math.abs(price) < 100) return null;
  return 100 * (price > 0 ? 100 / (price + 100) : -price / (-price + 100));
}

function Chart({ title, quotes, fields, percent = false, referenceLines = [] }: {
  title: string; quotes: Quote[];
  fields: { label: string; value: (quote: Quote) => number | null }[]; percent?: boolean; referenceLines?: Reference[];
}) {
  const books = [...new Set(quotes.map((quote) => quote.bookmaker_key))].sort();
  const series: Series[] = books.flatMap((book) => fields.map((field) => ({
    label: `${quotes.find((q) => q.bookmaker_key === book)?.bookmaker_title || book} · ${field.label}`,
    points: quotes.filter((q) => q.bookmaker_key === book).flatMap((q) => {
      const x = Date.parse(q.snapshot_timestamp), y = field.value(q);
      return Number.isFinite(x) && y !== null && Number.isFinite(y) ? [{ x, y }] : [];
    }).sort((a, b) => a.x - b.x),
  }))).filter((item) => item.points.length > 0);
  const points = series.flatMap((item) => item.points);
  if (!points.length) return <p className="text-sm">{title}: no observations available.</p>;
  const bounds = points.reduce((result, point) => ({
    minX: Math.min(result.minX, point.x), maxX: Math.max(result.maxX, point.x),
    minY: Math.min(result.minY, point.y), maxY: Math.max(result.maxY, point.y),
  }), { minX: Infinity, maxX: -Infinity, minY: Infinity, maxY: -Infinity });
  const { minX, maxX } = bounds;
  const minY = percent ? 0 : bounds.minY;
  const maxY = percent ? 100 : bounds.maxY;
  const px = (value: number) => 35 + (value - minX) / (maxX - minX || 1) * 250;
  const py = (value: number) => 110 - (value - minY) / (maxY - minY || 1) * 90;
  const colors = Array.from({ length: 6 }, (_, index) => `var(--chart-series-${index + 1})`);
  return <section className="mt-4">
    <h4 className="font-semibold">{title}</h4>
    <svg viewBox="0 0 300 135" className="w-full" fill="var(--color-ink)" role="img" aria-label={`${title} over time`}>
      <line x1="35" y1="20" x2="35" y2="110" stroke="var(--color-muted)" />
      <line x1="35" y1="110" x2="285" y2="110" stroke="var(--color-muted)" />
      <text x="1" y="24" fontSize="8">{maxY.toFixed(1)}{percent ? "%" : ""}</text>
      <text x="1" y="110" fontSize="8">{minY.toFixed(1)}{percent ? "%" : ""}</text>
      {series.map((item, index) => <g key={item.label}>
        <polyline fill="none" stroke={colors[index % colors.length]} strokeWidth="1.5"
          points={item.points.map((point) => `${px(point.x)},${py(point.y)}`).join(" ")} />
        {item.points.map((point, pointIndex) => <circle key={pointIndex} cx={px(point.x)} cy={py(point.y)} r="2" fill={colors[index % colors.length]}>
          <title>{item.label}: {point.y.toFixed(1)}{percent ? "%" : ""} · {new Date(point.x).toLocaleString()}</title>
        </circle>)}
      </g>)}
      {referenceLines.map((line) => <line key={line.label} x1="35" y1={py(line.value)} x2="285" y2={py(line.value)}
        stroke={line.color} strokeWidth="1.5" strokeDasharray={line.dashed}>
        <title>Current {line.label}: {line.value.toFixed(1)}%; reference only, not a historical series</title>
      </line>)}
      <text x="35" y="125" fontSize="7">{new Date(minX).toLocaleDateString()}</text>
      <text x="285" y="125" textAnchor="end" fontSize="7">{new Date(maxX).toLocaleDateString()}</text>
    </svg>
    <ul className="flex flex-wrap gap-x-3 text-xs">
      {series.map((item, index) => <li key={item.label} style={{ color: colors[index % colors.length] }}>{item.label}</li>)}
      {referenceLines.map((line) => <li key={line.label} style={{ color: line.color }}>
        Current {line.label}: {line.value.toFixed(1)}% ({line.dashed === "2 2" ? "short dashed" : "long dashed"})
      </li>)}
    </ul>
  </section>;
}

const numeric = (value: number | null | undefined) => typeof value === "number" && Number.isFinite(value) ? value : null;

export function OddsHistory({ gameId, intel, detail, quote, request, giModelWeight }: {
  gameId: string; intel: Game | undefined; detail: GamedayDetail; quote: Quote | undefined;
  request: (path: string, signal?: AbortSignal) => Promise<Page>;
  giModelWeight?: number;
}) {
  const [state, setState] = useState<State>({ status: "loading" });
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreError, setMoreError] = useState("");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setState({ status: "loading" });
    request(`gameday/games/${encodeURIComponent(gameId)}/odds-history`, controller.signal)
      .then((page) => setState({ status: "ready", items: page.items, asOf: page.as_of, nextOffset: page.next_offset, truncated: page.truncated }))
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setState({ status: "error", message: error instanceof Error ? error.message : "Odds history unavailable." });
      });
    return () => controller.abort();
  }, [gameId, request, retry]);

  async function loadMore() {
    if (state.status !== "ready" || state.nextOffset === null || loadingMore) return;
    setLoadingMore(true);
    setMoreError("");
    try {
      const page = await request(`gameday/games/${encodeURIComponent(gameId)}/odds-history?offset=${state.nextOffset}&as_of=${encodeURIComponent(state.asOf)}`);
      setState({ ...state, items: [...state.items, ...page.items], nextOffset: page.next_offset, truncated: page.truncated });
    } catch (error) {
      setMoreError(error instanceof Error ? error.message : "Could not load more history.");
    } finally {
      setLoadingMore(false);
    }
  }
  const estimates = references(intel, detail, quote, giModelWeight);
  return <section className="mt-4 border-t border-line pt-4" aria-label="Odds history">
    <h3 className="font-bold">Historical odds and implied probabilities</h3>
    <details className="text-sm text-muted">
    <summary className="cursor-pointer font-semibold">Disclaimer</summary>
    <p className="text-sm">Dashed lines are current reference estimates, not historical model forecasts.
      Mike is uncalibrated; its spread estimate uses the selected line and no-vig prices blended with its displayed score margin and configured model weight. It approximates continuous outcomes and does not model pushes.
      Liwei is research-only and unvalidated{detail.forecast.research_probability ? `, based on ${detail.forecast.research_probability.calibration_games} calibration-period games` : ""}.
      Probability of a tie or push is not shown as a line. Liwei spread estimates use {quote?.bookmaker_title || quote?.bookmaker_key || "the selected bookmaker"}’s current line.</p>
    {state.status === "ready" && <p>Implied probabilities include bookmaker margin; they are not model probabilities. Snapshots are not executable.</p>}
    </details>
    <p className="text-sm">Current moneyline: {estimates.moneyline.length ? estimates.moneyline.map((r) => `${r.label} ${r.value.toFixed(1)}%`).join(" · ") : "Mike and Liwei unavailable"}.
      Current spread: {estimates.spread.length ? estimates.spread.map((r) => `${r.label} ${r.value.toFixed(1)}%`).join(" · ") : "Mike and Liwei unavailable"}.</p>
    {(!detail.forecast.research_probability || !intel?.betting_analysis) &&
      <p className="text-sm text-warn">Some model estimates are unavailable: Liwei needs a forecast and at least 100 calibration games; Mike needs a matched Gameintel analysis.</p>}
    {state.status === "loading" && <p role="status">Loading odds history…</p>}
    {state.status === "error" && <p role="alert">{state.message} <button onClick={() => setRetry((n) => n + 1)}>Retry</button></p>}
    {state.status === "ready" && <>
    <p className="text-sm text-muted">All available books in loaded observations, through {new Date(state.asOf).toLocaleString()}.</p>
    {state.items.length === 0 && <p>No historical observations available.</p>}
    <Chart title="Moneyline prices (American)" quotes={state.items} fields={[
      { label: "home", value: (q) => numeric(q.home_h2h_price) }, { label: "away", value: (q) => numeric(q.away_h2h_price) },
    ]} />
    <Chart title="Spread lines" quotes={state.items} fields={[
      { label: "home", value: (q) => numeric(q.home_spread) }, { label: "away", value: (q) => numeric(q.away_spread) },
    ]} />
    <Chart title="Spread prices (American)" quotes={state.items} fields={[
      { label: "home", value: (q) => numeric(q.home_spread_price) }, { label: "away", value: (q) => numeric(q.away_spread_price) },
    ]} />
    <Chart title="Moneyline implied probability" quotes={state.items} percent referenceLines={estimates.moneyline} fields={[
      { label: "home", value: (q) => probability(q.home_h2h_price) }, { label: "away", value: (q) => probability(q.away_h2h_price) },
    ]} />
    <Chart title="Spread implied cover probability" quotes={state.items} percent referenceLines={estimates.spread} fields={[
      { label: "home", value: (q) => probability(q.home_spread_price) }, { label: "away", value: (q) => probability(q.away_spread_price) },
    ]} />
    {moreError && <p role="alert">{moreError}</p>}
    {state.truncated && <p role="alert">History exceeds the maximum available page range; older observations are not shown.</p>}
    {state.nextOffset !== null && <button className="rounded border border-field px-3 py-2" disabled={loadingMore} onClick={() => void loadMore()}>
      {loadingMore ? "Loading…" : "Load older observations"}
    </button>}
    </>}
  </section>;
}
