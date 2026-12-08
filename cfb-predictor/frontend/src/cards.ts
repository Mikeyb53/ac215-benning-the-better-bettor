// Turns the /week response into what a game card shows. Kept apart from the components so the
// betting logic for display is plain functions with plain tests.
import type { Game, Opportunity, Week } from "./api";

export type CardTag = "value" | "caution" | "none";

export type GameCardData = {
  gameId: number;
  away: string;
  home: string;
  neutral: boolean;
  awayColors: [string, string] | null;
  homeColors: [string, string] | null;
  kickoff: string;
  awayScore: number;
  homeScore: number;
  lineLabel: string;
  winChance: { team: string; model: number; market: number | null };
  bet: { label: string; ev: number } | null;
  tag: CardTag;
};

const MINUS = "−";

/** +3.5, −3.5, PK: a signed number in sportsbook style. */
export function signed(n: number): string {
  if (n === 0) return "PK";
  return n > 0 ? `+${n}` : `${MINUS}${Math.abs(n)}`;
}

/** American odds: −110, +140. */
export function price(n: number): string {
  return n > 0 ? `+${n}` : `${MINUS}${Math.abs(n)}`;
}

/** 0.061 → "+6.1%". */
export function percent(x: number, withSign = false): string {
  const v = (x * 100).toFixed(1);
  if (!withSign) return `${Math.round(x * 100)}%`;
  return x > 0 ? `+${v}%` : x < 0 ? `${MINUS}${v.replace("-", "")}%` : "0.0%";
}

/** Weeks above this are bowls and the playoff, one per seven days of the postseason (21 is the first).
 * Keep in sync with POSTSEASON_BASE in src/etl_worker/odds.py. */
export const POSTSEASON_BASE = 20;
export const POSTSEASON_WEEKS = 7;

/** "Week 9", or "Bowl week 1" for the first postseason week. */
export function weekLabel(week: number): string {
  return week > POSTSEASON_BASE ? `Bowl week ${week - POSTSEASON_BASE}` : `Week ${week}`;
}

export function kickoff(iso: string | null): string {
  if (!iso) return "Time TBA";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "Time TBA";
  return d.toLocaleString("en-US", { weekday: "short", hour: "numeric", minute: "2-digit" });
}

/** The line as the favorite sees it: "Ohio State −3.5". */
export function lineLabel(game: Game): string {
  if (!game.odds) return "No line yet";
  const s = game.odds.home_spread;
  if (s === 0) return "Pick'em";
  return s < 0 ? `${game.home_team} ${signed(s)}` : `${game.away_team} ${signed(-s)}`;
}

export function betLabel(o: Opportunity): string {
  return o.market === "spread" && o.line !== null
    ? `${o.pick} ${signed(o.line)} (${price(o.price)})`
    : `${o.pick} ML (${price(o.price)})`;
}

export function toCard(game: Game, opportunity?: Opportunity): GameCardData {
  const a = game.betting_analysis;
  const pHome = a?.model_home_win_prob ?? 0.5;
  const homeFavored = pHome >= 0.5;
  const marketHome = a?.moneyline?.market_home_win_prob_no_vig ?? null;
  return {
    gameId: game.game_id,
    away: game.away_team,
    home: game.home_team,
    neutral: game.neutral_site,
    awayColors: game.away_colors ?? null,
    homeColors: game.home_colors ?? null,
    kickoff: kickoff(game.start_date),
    awayScore: game.predicted_score[game.away_team],
    homeScore: game.predicted_score[game.home_team],
    lineLabel: lineLabel(game),
    winChance: {
      team: homeFavored ? game.home_team : game.away_team,
      model: homeFavored ? pHome : 1 - pHome,
      market: marketHome === null ? null : homeFavored ? marketHome : 1 - marketHome,
    },
    bet: opportunity ? { label: betLabel(opportunity), ev: opportunity["expected_value_per_$1"] } : null,
    tag: !opportunity ? "none" : opportunity.caution ? "caution" : "value",
  };
}

/** Cards for a week: games with a bet first (in the API's rank order), then the rest by kickoff. */
export function weekCards(week: Week): GameCardData[] {
  const byGame = new Map(week.opportunities.map((o) => [o.game_id, o]));
  const time = (g: Game) => (g.start_date ? Date.parse(g.start_date) : Infinity);
  const games = week.games.filter((g) => !g.completed);
  games.sort((x, y) => {
    const ox = byGame.get(x.game_id), oy = byGame.get(y.game_id);
    if (ox && oy) return ox.rank - oy.rank;
    if (ox || oy) return ox ? -1 : 1;
    return time(x) - time(y);
  });
  return games.map((g) => toCard(g, byGame.get(g.game_id)));
}

/** The matchup page's address for a game, as a game card's Details link uses it. */
export function matchupPath(home: string, away: string): string {
  return `/matchup?${new URLSearchParams({ home, away })}`;
}

export type Filter = "all" | "value" | "caution";

export function filterCards(cards: GameCardData[], filter: Filter, search: string): GameCardData[] {
  const q = search.trim().toLowerCase();
  return cards.filter((c) =>
    (filter === "all" || c.tag === filter) &&
    (!q || c.home.toLowerCase().includes(q) || c.away.toLowerCase().includes(q)));
}

/** Margin chart ticks every two touchdowns, inside [lo, hi]: few enough to read on a phone. */
export function marginTicks(lo: number, hi: number, step = 14): number[] {
  const out = [];
  for (let t = Math.ceil(lo / step) * step; t <= hi; t += step) out.push(t);
  return out;
}

/** The margin chart's x-range: 2.5 standard deviations either side of the prediction, widened to show zero and the line. */
export function marginDomain(margin: number, sd: number, lineAt: number | null): [number, number] {
  const marks = [0, margin, ...(lineAt === null ? [] : [lineAt])];
  return [Math.min(margin - 2.5 * sd, ...marks.map((m) => m - 7)), Math.max(margin + 2.5 * sd, ...marks.map((m) => m + 7))];
}
