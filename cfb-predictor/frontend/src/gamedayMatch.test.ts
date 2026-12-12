import { describe, expect, it } from "vitest";
import { matchGameintel } from "./gamedayMatch";
import type { Game } from "./api";
import type { UpcomingGame } from "./subscriberApi";

const game: UpcomingGame = { game_id: "canonical", home_team: "Home U", away_team: "Away U", commence_time: "2026-12-01T23:00:00Z" };
const prediction: Game = {
  game_id: 1, home_team: "Home U", away_team: "Away U", start_date: "2026-12-02T01:00:00Z",
  neutral_site: false, completed: false, odds: null, predicted_score: { "Home U": 28, "Away U": 17 },
  predicted_range_50: {}, betting_analysis: null,
};

describe("cross-feed game identity", () => {
  it("matches exact oriented names on adjacent UTC dates", () => {
    expect(matchGameintel([game], [prediction]).get("canonical")).toEqual(prediction);
  });
  it("matches Gameintel names inside the corresponding market team names", () => {
    const marketGame = { ...game, away_team: "  AWAY   U Eagles ", home_team: "Home U Wildcats" };
    expect(matchGameintel([marketGame], [prediction]).get("canonical")).toEqual(prediction);
  });
  it("does not match blank names, missing dates or distant matchups", () => {
    for (const candidate of [
      { ...prediction, home_team: " " },
      { ...prediction, away_team: "" },
      { ...prediction, start_date: null },
      { ...prediction, start_date: "2026-12-04T01:00:00Z" },
    ]) expect(matchGameintel([game], [candidate]).size).toBe(0);
  });
  it("aligns reversed predictions, colors, odds and probabilities to the market orientation", () => {
    const reversed: Game = {
      ...prediction, home_team: "Away U", away_team: "Home U",
      home_colors: ["#000001", "#000002"], away_colors: ["#000003", "#000004"],
      odds: { provider: "test", as_of: "2026-12-01", home_spread: -4, home_moneyline: -150, away_moneyline: 130 },
      betting_analysis: {
        predicted_margin_home: 11, margin_sd: 15, model_home_win_prob: 0.7,
        spread: { home_spread: -4, edge_points: 7, pick: "Away U", pick_line: -4, cover_prob: 0.65, "expected_value_per_$1": 0.2 },
        moneyline: { market_home_win_prob_no_vig: 0.6, market_away_win_prob_no_vig: 0.4,
          pick: "Away U", price: -150, win_prob: 0.7, "expected_value_per_$1": 0.1 },
      },
    };
    const result = matchGameintel([game], [reversed]).get(game.game_id)!;
    expect([result.home_team, result.away_team]).toEqual(["Home U", "Away U"]);
    expect(result.predicted_score).toEqual(prediction.predicted_score);
    expect(result.home_colors).toEqual(["#000003", "#000004"]);
    expect(result.odds).toMatchObject({ home_spread: 4, home_moneyline: 130, away_moneyline: -150 });
    expect(result.betting_analysis).toMatchObject({
      predicted_margin_home: -11, model_home_win_prob: expect.closeTo(0.3),
      spread: { home_spread: 4, pick: "Away U", pick_line: -4, cover_prob: 0.65 },
      moneyline: { market_home_win_prob_no_vig: 0.4, market_away_win_prob_no_vig: 0.6 },
    });
    expect(result.original_orientation).toEqual({ home: "Away U", away: "Home U" });
    expect(reversed.home_team).toBe("Away U");
  });
  it("matches the App State alias in either feed and with mascots", () => {
    const market = { ...game, home_team: "Appalachian State Mountaineers" };
    const intel = { ...prediction, home_team: "App State" };
    expect(matchGameintel([market], [intel]).get(game.game_id)).toEqual(intel);
    expect(matchGameintel([{ ...market, home_team: "App State Mountaineers" }],
      [{ ...intel, home_team: "Appalachian State" }]).size).toBe(1);
    expect(matchGameintel([{ ...market, home_team: "App Statewide" }], [intel]).size).toBe(0);
  });
  it("prefers the original GameIntel orientation when reversed duplicate market games exist", () => {
    const reversed = { ...game, game_id: "reverse", home_team: game.away_team, away_team: game.home_team };
    const matches = matchGameintel([reversed, game], [prediction]);
    expect([...matches.keys()]).toEqual(["canonical"]);
    expect(matchGameintel([reversed, { ...reversed, game_id: "other" }], [prediction]).size).toBe(0);
  });
  it("does not look for a team name in the wrong matchup segment or treat wildcard characters specially", () => {
    expect(matchGameintel([{ ...game, away_team: "Away U Home U", home_team: "Other" }], [prediction]).size).toBe(0);
    expect(matchGameintel([game], [{ ...prediction, away_team: "%" }]).size).toBe(0);
    expect(matchGameintel([game], [{ ...prediction, away_team: "_" }]).size).toBe(0);
  });
  it("rejects ambiguous matches in either direction", () => {
    expect(matchGameintel([game], [prediction, { ...prediction, game_id: 2 }]).size).toBe(0);
    expect(matchGameintel([game, { ...game, game_id: "other" }], [prediction]).size).toBe(0);
    expect(matchGameintel([{ ...game, away_team: "Away U Eagles" }], [
      prediction, { ...prediction, game_id: 2, away_team: "Away" },
    ]).size).toBe(0);
  });
});
