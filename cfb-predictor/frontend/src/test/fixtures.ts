// A small /week response in the orchestrator's real shape: one value bet, one caution bet,
// one game with no bet and one game already played.
import type { Game, Opportunity, Week } from "../api";

function game(id: number, away: string, home: string, opts: Partial<Game> = {}): Game {
  return {
    game_id: id,
    home_team: home,
    away_team: away,
    start_date: "2026-11-21T17:00:00.000Z",
    neutral_site: false,
    completed: false,
    odds: { provider: "DraftKings", as_of: "2026-11-21T09:00:00+00:00", home_spread: -3.5, home_moneyline: -165, away_moneyline: 140 },
    predicted_score: { [home]: 28.9, [away]: 22.6 },
    predicted_range_50: { [home]: [21, 33], [away]: [18, 30] },
    home_colors: ["#ba0c2f", "#a7b1b7"],
    away_colors: ["#00274c", "#ffcb05"],
    betting_analysis: {
      predicted_margin_home: 6.3,
      margin_sd: 17.05,
      spread: { home_spread: -3.5, edge_points: 2.8, pick: home, pick_line: -3.5, cover_prob: 0.556, "expected_value_per_$1": 0.061 },
      model_home_win_prob: 0.58,
      moneyline: { market_home_win_prob_no_vig: 0.52, market_away_win_prob_no_vig: 0.48, pick: away, price: 140,
        win_prob: 0.45, "expected_value_per_$1": 0.08 },
    },
    ...opts,
  };
}

function bet(g: Game, rank: number, caution = false, ev = 0.061): Opportunity {
  return {
    game_id: g.game_id, home_team: g.home_team, away_team: g.away_team, matchup: `${g.away_team} at ${g.home_team}`,
    start_date: g.start_date, market: "spread", pick: g.home_team, line: -3.5, price: -110, win_prob: 0.556,
    "expected_value_per_$1": ev, edge_points: caution ? 8.2 : 2.8, caution, rank,
  };
}

export function sampleWeek(): Week {
  const osu = game(1, "Michigan", "Ohio State");
  const ore = game(2, "Oregon", "Washington", { start_date: "2026-11-21T20:30:00.000Z" });
  const tex = game(3, "Texas A&M", "Texas", { start_date: "2026-11-22T00:30:00.000Z" });
  const done = game(4, "Navy", "Army", { completed: true });
  return {
    season: 2026,
    week: 12,
    games: [tex, ore, osu, done],
    opportunities: [bet(osu, 1), bet(ore, 2, true, 0.148)],
    skipped: [],
  };
}
