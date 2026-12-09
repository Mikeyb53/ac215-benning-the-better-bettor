import { describe, expect, it } from "vitest";
import { betLabel, filterCards, kickoff, lineLabel, percent, price, signed, toCard, weekCards, weekLabel } from "./cards";
import { sampleWeek } from "./test/fixtures";

describe("number formats", () => {
  it("signs lines and prices the sportsbook way", () => {
    expect(signed(3.5)).toBe("+3.5");
    expect(signed(-3.5)).toBe("−3.5");
    expect(signed(0)).toBe("PK");
    expect(price(140)).toBe("+140");
    expect(price(-110)).toBe("−110");
  });

  it("shows probabilities and expected values as percentages", () => {
    expect(percent(0.58)).toBe("58%");
    expect(percent(0.061, true)).toBe("+6.1%");
    expect(percent(-0.152, true)).toBe("−15.2%");
    expect(percent(0, true)).toBe("0.0%");
  });

  it("names regular weeks by number and postseason weeks as bowl weeks", () => {
    expect(weekLabel(9)).toBe("Week 9");
    expect(weekLabel(20)).toBe("Week 20");
    expect(weekLabel(21)).toBe("Bowl week 1");
    expect(weekLabel(23)).toBe("Bowl week 3");
  });

  it("says Time TBA when the kickoff is missing or unreadable", () => {
    expect(kickoff(null)).toBe("Time TBA");
    expect(kickoff("not a date")).toBe("Time TBA");
    expect(kickoff("2026-11-21T17:00:00.000Z")).toMatch(/\d/);
  });
});

describe("game cards", () => {
  const week = sampleWeek();

  it("names the favorite in the line", () => {
    expect(lineLabel(week.games[2])).toBe("Ohio State −3.5");
    const dog = { ...week.games[2], odds: { ...week.games[2].odds!, home_spread: 2.5 } };
    expect(lineLabel(dog)).toBe("Michigan −2.5");
    expect(lineLabel({ ...week.games[2], odds: null })).toBe("No line yet");
  });

  it("labels spread and moneyline bets", () => {
    expect(betLabel(week.opportunities[0])).toBe("Ohio State −3.5 (−110)");
    expect(betLabel({ ...week.opportunities[0], market: "moneyline", line: null, price: 140 })).toBe("Ohio State ML (+140)");
  });

  it("compares the model and the no-vig market for the model's favorite", () => {
    const card = toCard(week.games[2], week.opportunities[0]);
    expect(card.winChance).toEqual({ team: "Ohio State", model: 0.58, market: 0.52 });
    expect(card.tag).toBe("value");
    expect(card.bet?.ev).toBe(0.061);
  });

  it("flips to the away team when the model favors it, and copes with no moneyline", () => {
    const g = week.games[2];
    const away = { ...g, betting_analysis: { ...g.betting_analysis!, model_home_win_prob: 0.3, moneyline: null } };
    const card = toCard(away);
    expect(card.winChance.team).toBe("Michigan");
    expect(card.winChance.model).toBeCloseTo(0.7);
    expect(card.winChance.market).toBeNull();
    expect(card.tag).toBe("none");
    expect(card.bet).toBeNull();
  });

  it("puts bets first in rank order, drops played games, and sorts the rest by kickoff", () => {
    const cards = weekCards(week);
    expect(cards.map((c) => c.home)).toEqual(["Ohio State", "Washington", "Texas"]);
    expect(cards[1].tag).toBe("caution");
  });

  it("filters by tag and by team name", () => {
    const cards = weekCards(week);
    expect(filterCards(cards, "value", "")).toHaveLength(1);
    expect(filterCards(cards, "caution", "")).toHaveLength(1);
    expect(filterCards(cards, "all", "texas")).toHaveLength(1);
    expect(filterCards(cards, "all", "  MICHIGAN ")).toHaveLength(1);
  });
});
