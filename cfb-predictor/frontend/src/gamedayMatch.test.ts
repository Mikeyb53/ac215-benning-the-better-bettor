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
  it("does not match reversed teams, blank names, missing dates or distant matchups", () => {
    for (const candidate of [
      { ...prediction, home_team: "Away U", away_team: "Home U" },
      { ...prediction, home_team: " " },
      { ...prediction, away_team: "" },
      { ...prediction, start_date: null },
      { ...prediction, start_date: "2026-12-04T01:00:00Z" },
    ]) expect(matchGameintel([game], [candidate]).size).toBe(0);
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
