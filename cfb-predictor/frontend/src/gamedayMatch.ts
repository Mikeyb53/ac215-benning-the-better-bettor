import type { Game } from "./api";
import type { UpcomingGame } from "./subscriberApi";

const name = (value: string) => value.trim().replace(/\s+/g, " ").toLocaleLowerCase("en-US");

function utcDay(value: string | null): number | null {
  if (!value) return null;
  const timestamp = Date.parse(value);
  return Number.isFinite(timestamp) ? Math.floor(timestamp / 86_400_000) : null;
}

export function matchGameintel(games: UpcomingGame[], predictions: Game[]): Map<string, Game> {
  const candidates = games.map((game) => {
    const day = utcDay(game.display_commence_time ?? game.commence_time);
    if (day === null) return [];
    return predictions.map((prediction, index) => ({ prediction, index })).filter(({ prediction }) => {
      const predictionDay = utcDay(prediction.start_date);
      const home = name(prediction.home_team);
      const away = name(prediction.away_team);
      return predictionDay !== null && Math.abs(predictionDay - day) <= 1
        && home.length > 0 && away.length > 0
        && name(game.home_team).includes(home)
        && name(game.away_team).includes(away);
    });
  });
  const counts = new Map<number, number>();
  for (const choices of candidates) for (const { index } of choices) counts.set(index, (counts.get(index) ?? 0) + 1);
  const matches = new Map<string, Game>();
  games.forEach((game, index) => {
    const choices = candidates[index];
    if (choices.length === 1 && counts.get(choices[0].index) === 1) matches.set(game.game_id, choices[0].prediction);
  });
  return matches;
}
