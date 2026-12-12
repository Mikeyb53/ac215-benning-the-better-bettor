import { describe, expect, it } from "vitest";
import type { Game } from "./api";
import type { UpcomingGame } from "./subscriberApi";
import { resolveGametimeConflicts } from "./gametimeConflicts";

const first: UpcomingGame = {
  game_id: "a", away_team: "Navy", home_team: "Army", commence_time: "2026-12-12T18:00:00Z",
};
const reversed = { ...first, game_id: "b", away_team: " army ", home_team: "NAVY", commence_time: "2026-12-12T20:00:00Z" };
const prediction: Game = {
  game_id: 1, away_team: "Army", home_team: "Navy", start_date: reversed.commence_time,
  neutral_site: true, completed: false, odds: null, predicted_score: {}, predicted_range_50: {}, betting_analysis: null,
};

describe("Gametime team conflicts", () => {
  it("prefers the uniquely matched GameIntel orientation even when it starts later", () => {
    const result = resolveGametimeConflicts([first, reversed], new Map([["b", prediction]]));
    expect(result.games.map((game) => game.game_id)).toEqual(["b"]);
    expect(result.suppressed).toBe(1);
  });

  it("chooses the earliest kickoff when neither or both games match", () => {
    for (const matches of [new Map<string, Game>(), new Map([["a", prediction], ["b", prediction]])]) {
      expect(resolveGametimeConflicts([reversed, first], matches).games).toEqual([first]);
    }
  });

  it("handles overlapping different opponents, display time, ties, invalid dates and empty names deterministically", () => {
    const other = { ...first, game_id: "c", away_team: "Other", display_commence_time: "2026-12-12T16:00:00Z" };
    const invalid = { ...first, game_id: "d", home_team: "Else", away_team: "", commence_time: "invalid" };
    const tied = { ...first, game_id: "0" };
    const result = resolveGametimeConflicts([first, invalid, other, tied], new Map());
    expect(result.games.map((game) => game.game_id)).toEqual(["d", "c"]);
    expect(result.suppressed).toBe(2);
  });
});
