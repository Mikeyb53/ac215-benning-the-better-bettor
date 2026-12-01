import { expect, it } from "vitest";
import { comparisonProbabilities, outcomes } from "./comparisonProbabilities";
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
