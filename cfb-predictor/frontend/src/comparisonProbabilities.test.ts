import { expect, it } from "vitest";
import { comparisonProbabilities, gametimeGiSpreadProbability, outcomes } from "./comparisonProbabilities";
import type { Game } from "./api";
import type { GamedayDetail, Quote } from "./subscriberApi";

const quote: Quote = { bookmaker_key: "book", snapshot_timestamp: "2026-11-30T12:00:00Z",
  away_h2h_price: 130, home_h2h_price: -150, away_spread: 3, home_spread: -3,
  away_spread_price: 100, home_spread_price: -120, research_cover_probability: { away: 0.35, home: 0.6, push: 0.05 } };
const intel = { home_team: "Home", away_team: "Away",
  betting_analysis: { model_home_win_prob: 0.6, spread: { home_spread: -3, pick: "Away", cover_prob: 0.55 } } } as Game;
const detail = { forecast: { research_probability: { moneyline: { away: 0.4, home: 0.55, push: 0.05 } } } } as GamedayDetail;

it("uses the selected quote and preserves GI's selected-side spread probability", () => {
  const result = comparisonProbabilities(intel, detail, quote, false, false);
  expect(result.spread.GI).toEqual({ kind: "partial", side: "away", probability: 0.55 });
  expect(result.spread.MI).toEqual({ kind: "outcomes", values: quote.research_cover_probability });
  expect(result.spread.BM.kind).toBe("outcomes");
  expect(comparisonProbabilities(intel, detail, { ...quote, home_spread: -4 }, false, false).spread)
    .toMatchObject({ GI: { kind: "unavailable" }, BM: { kind: "unavailable" } });
  expect(comparisonProbabilities(intel, detail, undefined, false, false).moneyline.BM).toEqual({ kind: "unavailable" });
});

it("rejects invalid probabilities and reports loading independently", () => {
  expect(outcomes({ away: 0.7, home: 0.4, push: 0 })).toEqual({ kind: "unavailable" });
  expect(outcomes({ away: NaN, home: 0.5, push: 0 })).toEqual({ kind: "unavailable" });
  const result = comparisonProbabilities(intel, detail, quote, false, true);
  expect(result.moneyline.GI.kind).toBe("outcomes");
  expect(result.moneyline.MI.kind).toBe("loading");
  expect(result.moneyline.BM.kind).toBe("loading");
  expect(result.spread.GI.kind).toBe("loading");
});

it("recomputes GI at the selected line and blends the selected side with no-vig prices", () => {
  const game = { ...intel, predicted_score: { Home: 30.1, Away: 24 },
    betting_analysis: { ...intel.betting_analysis!, margin_sd: 15,
      spread: { ...intel.betting_analysis!.spread, home_spread: -2.5 } } };
  const result = gametimeGiSpreadProbability(game, quote, 0.5);
  expect(result.kind).toBe("partial");
  if (result.kind !== "partial") throw new Error("expected GI probability");
  expect(result.side).toBe("home");
  expect(result.probability).toBeCloseTo(0.551802, 5);
  const shifted = gametimeGiSpreadProbability(game, { ...quote, home_spread: -7, away_spread: 7 }, 0.5);
  expect(shifted.kind).toBe("partial");
  if (shifted.kind !== "partial") throw new Error("expected GI probability");
  expect(shifted.side).toBe("away");
  expect(shifted.probability).toBeCloseTo(0.501092, 5);
  expect(gametimeGiSpreadProbability({ ...game, predicted_score: { Home: 30, Away: 24 } },
    { ...quote, home_spread: -6, away_spread: 6 }, 0.5))
    .toEqual({ kind: "unavailable" });
  expect(gametimeGiSpreadProbability(game, quote, 0)).toEqual({ kind: "partial", side: "home", probability: 12 / 23, continuousApproximation: true });
  const modelOnly = gametimeGiSpreadProbability(game, quote, 1);
  expect(modelOnly.kind).toBe("partial");
  if (modelOnly.kind !== "partial") throw new Error("expected GI probability");
  expect(modelOnly.probability).toBeCloseTo(0.581864, 5);
});

it("does not fabricate GI probabilities when inputs are missing or invalid", () => {
  const game = { ...intel, predicted_score: { Home: 30, Away: 24 },
    betting_analysis: { ...intel.betting_analysis!, margin_sd: 15 } };
  for (const [q, weight] of [
    [undefined, 0.5], [{ ...quote, home_spread_price: null }, 0.5],
    [{ ...quote, home_spread_price: -110.5 }, 0.5],
    [{ ...quote, away_spread: 4 }, 0.5], [quote, undefined], [quote, 1.1],
  ] as const) {
    expect(gametimeGiSpreadProbability(game, q, weight)).toEqual({ kind: "unavailable" });
  }
  expect(gametimeGiSpreadProbability({ ...game, betting_analysis: { ...game.betting_analysis, margin_sd: 0 } }, quote, 0.5))
    .toEqual({ kind: "unavailable" });
  expect(gametimeGiSpreadProbability({ ...game, predicted_score: { Home: NaN, Away: 24 } }, quote, 0.5))
    .toEqual({ kind: "unavailable" });
});
