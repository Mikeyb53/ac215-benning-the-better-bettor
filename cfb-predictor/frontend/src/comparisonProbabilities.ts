import type { Game } from "./api";
import type { Comparison, Side } from "./gametimeComparison";
import { impliedProbability, marketProbabilities } from "./moneylineProbability";
import type { GamedayDetail, OutcomeProbabilities, Quote } from "./subscriberApi";

export type NodeProbability =
  | { kind: "outcomes"; values: OutcomeProbabilities; conditionalOnNoPush?: boolean }
  | { kind: "partial"; side: Side; probability: number; continuousApproximation?: boolean }
  | { kind: "loading" }
  | { kind: "unavailable" };
export type NodeProbabilities = Record<keyof Comparison, NodeProbability>;

const probability = (value: number | null | undefined): value is number =>
  typeof value === "number" && Number.isFinite(value) && value >= 0 && value <= 1;

export function outcomes(value: OutcomeProbabilities | null | undefined): NodeProbability {
  return value && probability(value.away) && probability(value.home) && probability(value.push)
    && Math.abs(value.away + value.home + value.push - 1) < 0.001
    ? { kind: "outcomes", values: value } : { kind: "unavailable" };
}

export function gametimeGiSpreadProbability(intel: Game | undefined, quote: Quote | undefined,
  modelWeight: number | undefined): NodeProbability {
  const analysis = intel?.betting_analysis;
  const homeScore = intel?.predicted_score?.[intel.home_team];
  const awayScore = intel?.predicted_score?.[intel.away_team];
  const line = quote?.home_spread;
  const awayLine = quote?.away_spread;
  const sd = analysis?.margin_sd;
  const homePrice = quote?.home_spread_price;
  const awayPrice = quote?.away_spread_price;
  if (!probability(modelWeight) || typeof homeScore !== "number" || !Number.isFinite(homeScore)
      || typeof awayScore !== "number" || !Number.isFinite(awayScore)
      || typeof line !== "number" || !Number.isFinite(line)
      || typeof awayLine !== "number" || !Number.isFinite(awayLine) || Math.abs(line + awayLine) > 1e-9
      || typeof sd !== "number" || !Number.isFinite(sd) || sd <= 0
      || typeof homePrice !== "number" || !Number.isInteger(homePrice)
      || typeof awayPrice !== "number" || !Number.isInteger(awayPrice)) return { kind: "unavailable" };
  const homeImplied = impliedProbability(homePrice);
  const awayImplied = impliedProbability(awayPrice);
  const edge = homeScore - awayScore + line;
  if (homeImplied === null || awayImplied === null || !Number.isFinite(edge) || edge === 0) return { kind: "unavailable" };
  const side: Side = edge > 0 ? "home" : "away";
  const z = Math.abs(edge) / sd;
  // Standard normal CDF approximation; absolute error is below 0.0000001.
  const t = 1 / (1 + 0.2316419 * z);
  const tail = Math.exp(-z * z / 2) / Math.sqrt(2 * Math.PI)
    * t * (0.319381530 + t * (-0.356563782 + t * (1.781477937 + t * (-1.821255978 + t * 1.330274429))));
  const market = (side === "home" ? homeImplied : awayImplied) / (homeImplied + awayImplied);
  return { kind: "partial", side, probability: modelWeight * (1 - tail) + (1 - modelWeight) * market, continuousApproximation: true };
}

export function comparisonProbabilities(intel: Game | undefined, detail: GamedayDetail | undefined,
  quote: Quote | undefined, giLoading: boolean, detailLoading: boolean,
  selectedBookWeight?: { modelWeight: number | undefined }): { moneyline: NodeProbabilities; spread: NodeProbabilities } {
  const giHome = intel?.betting_analysis?.model_home_win_prob;
  const [away, home] = marketProbabilities(quote);
  const spread = intel?.betting_analysis?.spread;
  const giSpread: NodeProbability = spread && quote && typeof quote.home_spread === "number"
    && Number.isFinite(quote.home_spread) && spread.home_spread === quote.home_spread
    && probability(spread.cover_prob) && (spread.pick === intel?.home_team || spread.pick === intel?.away_team)
    ? { kind: "partial", side: spread.pick === intel.home_team ? "home" : "away", probability: spread.cover_prob }
    : { kind: "unavailable" };
  const awayPrice = impliedProbability(quote?.away_spread_price);
  const homePrice = impliedProbability(quote?.home_spread_price);
  const validLines = typeof quote?.home_spread === "number" && Number.isFinite(quote.home_spread)
    && typeof quote.away_spread === "number" && Number.isFinite(quote.away_spread)
    && Math.abs(quote.home_spread + quote.away_spread) < 1e-9;
  const bmSpread: NodeProbability = validLines && awayPrice !== null && homePrice !== null
    ? { kind: "outcomes", values: { away: awayPrice / (awayPrice + homePrice), home: homePrice / (awayPrice + homePrice), push: 0 }, conditionalOnNoPush: true }
    : { kind: "unavailable" as const };
  return {
    moneyline: {
      GI: giLoading ? { kind: "loading" } : probability(giHome) ? outcomes({ away: 1 - giHome, home: giHome, push: 0 }) : { kind: "unavailable" },
      MI: detailLoading ? { kind: "loading" } : outcomes(detail?.forecast.research_probability?.moneyline),
      BM: detailLoading ? { kind: "loading" } : away !== null && home !== null ? outcomes({ away, home, push: 0 }) : { kind: "unavailable" },
    },
    spread: {
      GI: giLoading || detailLoading ? { kind: "loading" }
        : selectedBookWeight ? gametimeGiSpreadProbability(intel, quote, selectedBookWeight.modelWeight) : giSpread,
      MI: detailLoading ? { kind: "loading" } : outcomes(quote?.research_cover_probability),
      BM: detailLoading ? { kind: "loading" } : bmSpread,
    },
  };
}
