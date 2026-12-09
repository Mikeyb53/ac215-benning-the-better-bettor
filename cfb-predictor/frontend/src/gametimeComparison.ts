import type { Game } from "./api";
import type { GamedayDetail, Quote } from "./subscriberApi";

export type Side = "home" | "away";
export type Comparison = { GI: Side | null; MI: Side | null; BM: Side | null };

function side(value: number | null | undefined): Side | null {
  if (typeof value !== "number" || !Number.isFinite(value) || value === 0) return null;
  return value > 0 ? "home" : "away";
}

export function spreadCoverSide(homeMargin: number | null | undefined, homeSpread: number | null | undefined): Side | null {
  return typeof homeMargin === "number" && Number.isFinite(homeMargin)
    && typeof homeSpread === "number" && Number.isFinite(homeSpread)
    ? side(homeMargin + homeSpread) : null;
}

function margin(home: number | undefined, away: number | undefined): number | null {
  return typeof home === "number" && Number.isFinite(home) && typeof away === "number" && Number.isFinite(away)
    ? home - away : null;
}

function validPrice(value: number | null): value is number {
  return typeof value === "number" && Number.isInteger(value) && Math.abs(value) >= 100;
}

function implied(value: number): number {
  return value > 0 ? 100 / (value + 100) : -value / (-value + 100);
}

export function comparisons(intel: Game | undefined, detail: GamedayDetail | undefined, quote: Quote | undefined):
  { moneyline: Comparison; spread: Comparison } {
  const gi = intel ? margin(intel.predicted_score[intel.home_team], intel.predicted_score[intel.away_team]) : null;
  const mi = detail?.forecast.prediction
    ? margin(detail.forecast.prediction.home_points, detail.forecast.prediction.away_points) : null;
  const line = quote?.home_spread;
  const validLine = typeof line === "number" && Number.isFinite(line);
  const bmMoneyline = quote && validPrice(quote.home_h2h_price) && validPrice(quote.away_h2h_price)
    ? side(implied(quote.home_h2h_price) - implied(quote.away_h2h_price)) : null;
  return {
    moneyline: { GI: side(gi), MI: side(mi), BM: bmMoneyline },
    spread: {
      GI: spreadCoverSide(gi, line),
      MI: spreadCoverSide(mi, line),
      BM: validLine ? side(-line) : null,
    },
  };
}
