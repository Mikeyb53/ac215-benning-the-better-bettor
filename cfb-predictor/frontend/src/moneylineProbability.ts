import type { Quote } from "./subscriberApi";

export function impliedProbability(value: number | null | undefined) {
  if (typeof value !== "number" || !Number.isFinite(value) || Math.abs(value) < 100) return null;
  return value > 0 ? 100 / (value + 100) : -value / (-value + 100);
}

export function marketProbabilities(quote: Quote | undefined): [number | null, number | null] {
  const away = impliedProbability(quote?.away_h2h_price);
  const home = impliedProbability(quote?.home_h2h_price);
  if (away === null || home === null) return [null, null];
  return [away / (away + home), home / (away + home)];
}
