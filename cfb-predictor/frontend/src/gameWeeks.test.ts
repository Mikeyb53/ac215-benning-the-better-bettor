import { expect, it } from "vitest";
import { gameWeek, overlappingGameintelWeeks } from "./gameWeeks";

it("uses local Monday boundaries across years, including Sunday and invalid dates", () => {
  const now = new Date(2026, 11, 27, 12);
  const game = (date: Date) => ({
    game_id: "1", home_team: "H", away_team: "A", commence_time: date.toISOString(),
  });

  expect(gameWeek(game(new Date(2026, 11, 27, 23)), now)).toBe(0);
  expect(gameWeek(game(new Date(2026, 11, 28, 0)), now)).toBe(1);
  expect(gameWeek(game(new Date(2027, 0, 4, 12)), now)).toBe(2);
  expect(gameWeek({ ...game(now), commence_time: "invalid" }, now)).toBeNull();
});

it("includes every overlapping GameIntel window across the new year and validates metadata", () => {
  const now = new Date(2026, 11, 20, 12);
  const windows = [
    { week: 22, start: "2026-12-19T08:00:00Z", end: "2026-12-26T08:00:00Z" },
    { week: 23, start: "2026-12-26T08:00:00Z", end: "2027-01-02T08:00:00Z" },
    { week: 24, start: "2027-01-02T08:00:00Z", end: "2027-01-09T08:00:00Z" },
    { week: 25, start: "2027-01-16T08:00:00Z", end: "2027-01-23T08:00:00Z" },
  ];
  const overlapping = overlappingGameintelWeeks(windows, 2, now);
  expect(overlapping).toEqual(expect.arrayContaining([23, 24]));
  expect(overlapping).not.toContain(25);
  expect(() => overlappingGameintelWeeks([{ week: 1, start: "invalid", end: "invalid" }], 1, now))
    .toThrow("invalid week calendar");
});
