import type { Game } from "./api";
import type { UpcomingGame } from "./subscriberApi";

const name = (value: string) => value.trim().replace(/\s+/g, " ").toLocaleLowerCase("en-US")
  .replace(/^app state(?=$|[\s])/u, "appalachian state");

export type MatchedGame = Game & { original_orientation?: { home: string; away: string } };

function utcDay(value: string | null): number | null {
  if (!value) return null;
  const timestamp = Date.parse(value);
  return Number.isFinite(timestamp) ? Math.floor(timestamp / 86_400_000) : null;
}

function reversePrediction(prediction: Game): MatchedGame {
  const analysis = prediction.betting_analysis;
  const odds = prediction.odds;
  return {
    ...prediction,
    home_team: prediction.away_team,
    away_team: prediction.home_team,
    home_colors: prediction.away_colors,
    away_colors: prediction.home_colors,
    original_orientation: { home: prediction.home_team, away: prediction.away_team },
    odds: odds && { ...odds, home_spread: -odds.home_spread,
      home_moneyline: odds.away_moneyline, away_moneyline: odds.home_moneyline },
    betting_analysis: analysis && {
      ...analysis,
      predicted_margin_home: -analysis.predicted_margin_home,
      model_home_win_prob: 1 - analysis.model_home_win_prob,
      spread: { ...analysis.spread, home_spread: -analysis.spread.home_spread },
      moneyline: analysis.moneyline && {
        ...analysis.moneyline,
        market_home_win_prob_no_vig: analysis.moneyline.market_away_win_prob_no_vig,
        market_away_win_prob_no_vig: analysis.moneyline.market_home_win_prob_no_vig,
      },
    },
  };
}

export function matchGameintel(games: UpcomingGame[], predictions: Game[]): Map<string, MatchedGame> {
  const candidates = games.map((game) => {
    const day = utcDay(game.display_commence_time ?? game.commence_time);
    if (day === null) return [];
    return predictions.flatMap((prediction, index) => {
      const predictionDay = utcDay(prediction.start_date);
      const home = name(prediction.home_team);
      const away = name(prediction.away_team);
      if (predictionDay === null || Math.abs(predictionDay - day) > 1 || !home || !away) return [];
      const direct = name(game.home_team).includes(home) && name(game.away_team).includes(away);
      const reversed = name(game.home_team).includes(away) && name(game.away_team).includes(home);
      if (direct === reversed) return [];
      return [{ prediction, index, reversed }];
    });
  });
  const directMatches = new Set<number>();
  for (const choices of candidates) for (const choice of choices) if (!choice.reversed) directMatches.add(choice.index);
  const preferred = candidates.map((choices) => choices.filter((choice) => !choice.reversed || !directMatches.has(choice.index)));
  const counts = new Map<number, number>();
  for (const choices of preferred) for (const { index } of choices) counts.set(index, (counts.get(index) ?? 0) + 1);
  const matches = new Map<string, MatchedGame>();
  games.forEach((game, index) => {
    const choices = preferred[index];
    if (choices.length === 1 && counts.get(choices[0].index) === 1) {
      const choice = choices[0];
      matches.set(game.game_id, choice.reversed ? reversePrediction(choice.prediction) : choice.prediction);
    }
  });
  return matches;
}
