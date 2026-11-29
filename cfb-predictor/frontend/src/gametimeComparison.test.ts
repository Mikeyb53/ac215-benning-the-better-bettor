import { describe, expect, it } from "vitest";
import { comparisons } from "./gametimeComparison";
import type { Game } from "./api";
import type { GamedayDetail, Quote } from "./subscriberApi";

const intel: Game = {
  game_id: 1, start_date: "2026-01-01T00:00:00Z", neutral_site: false, completed: false,
  home_team: "H", away_team: "A", predicted_score: { H: 28, A: 20 }, predicted_range_50: {},
  betting_analysis: null, odds: null,
};
const detail: GamedayDetail = {
  game: { home_team: "H", away_team: "A", commence_time: "2026-01-01T00:00:00Z" },
  as_of: "2025-12-31T00:00:00Z", forecast: { status: "available", prediction: { home_points: 24, away_points: 20, home_margin: 4 } },
  quotes: [], warnings: [],
};
const quote: Quote = {
  bookmaker_key: "b", snapshot_timestamp: "2026-01-01T00:00:00Z",
  home_spread: -6, away_spread: 6, home_h2h_price: -150, away_h2h_price: 130,
};

describe("Gametime comparisons", () => {
  it("uses score winner, market favorite and the same bookmaker spread for model cover", () => {
    expect(comparisons(intel, detail, quote)).toEqual({
      moneyline: { GI: "home", MI: "home", BM: "home" },
      spread: { GI: "home", MI: "away", BM: "home" },
    });
  });
  it("leaves ties, pushes, missing and invalid observations undecided", () => {
    expect(comparisons(intel, detail, { ...quote, home_spread: -8, home_h2h_price: 0 }).spread.GI).toBeNull();
    expect(comparisons(intel, detail, { ...quote, home_h2h_price: 0 }).moneyline.BM).toBeNull();
    expect(comparisons(undefined, undefined, undefined)).toEqual({
      moneyline: { GI: null, MI: null, BM: null }, spread: { GI: null, MI: null, BM: null },
    });
    expect(comparisons(intel, detail, { ...quote, home_spread: 0, home_h2h_price: -110, away_h2h_price: -110 }).moneyline.BM).toBeNull();
  });
});
