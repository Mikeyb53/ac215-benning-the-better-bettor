import type { Game } from "./api";
import type { Comparison, Side } from "./gametimeComparison";
import { impliedProbability, marketProbabilities } from "./moneylineProbability";
import type { GamedayDetail, OutcomeProbabilities, Quote } from "./subscriberApi";

export type NodeProbability =
  | { kind: "outcomes"; values: OutcomeProbabilities; conditionalOnNoPush?: boolean }
  | { kind: "partial"; side: Side; probability: number }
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

export function comparisonProbabilities(intel: Game | undefined, detail: GamedayDetail | undefined,
  quote: Quote | undefined, giLoading: boolean, detailLoading: boolean): { moneyline: NodeProbabilities; spread: NodeProbabilities } {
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
      GI: giLoading || detailLoading ? { kind: "loading" } : giSpread,
      MI: detailLoading ? { kind: "loading" } : outcomes(quote?.research_cover_probability),
      BM: detailLoading ? { kind: "loading" } : bmSpread,
    },
  };
}
