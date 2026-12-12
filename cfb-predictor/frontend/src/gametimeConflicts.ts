import type { Game } from "./api";
import type { UpcomingGame } from "./subscriberApi";

const teamKey = (name: string) => name.trim().replace(/\s+/g, " ").toLocaleLowerCase("en-US");

export function resolveGametimeConflicts(games: UpcomingGame[], matches: ReadonlyMap<string, Game>) {
  const sorted = [...games].sort((a, b) => {
    const preference = Number(matches.has(b.game_id)) - Number(matches.has(a.game_id));
    if (preference) return preference;
    const aTime = Date.parse(a.display_commence_time ?? a.commence_time);
    const bTime = Date.parse(b.display_commence_time ?? b.commence_time);
    const timeOrder = (Number.isFinite(aTime) ? aTime : Infinity) - (Number.isFinite(bTime) ? bTime : Infinity);
    return timeOrder || a.game_id.localeCompare(b.game_id);
  });
  const seen = new Set<string>();
  const selected = new Set<UpcomingGame>();
  let suppressed = 0;
  for (const game of sorted) {
    const teams = [teamKey(game.home_team), teamKey(game.away_team)].filter(Boolean);
    if (teams.some((team) => seen.has(team))) {
      suppressed++;
      continue;
    }
    selected.add(game);
    teams.forEach((team) => seen.add(team));
  }
  return { games: games.filter((game) => selected.has(game)), suppressed };
}
