import type { UpcomingGame } from "./subscriberApi";
import type { WeekWindow } from "./api";

function localMonday(date: Date): number {
  const day = new Date(date.getFullYear(), date.getMonth(), date.getDate());
  day.setDate(day.getDate() - (day.getDay() + 6) % 7);
  return Date.UTC(day.getFullYear(), day.getMonth(), day.getDate());
}

export function gameWeek(game: UpcomingGame, now: Date): number | null {
  const date = new Date(game.display_commence_time ?? game.commence_time);
  if (!Number.isFinite(date.getTime())) return null;
  return Math.floor((localMonday(date) - localMonday(now)) / 604_800_000);
}

export function overlappingGameintelWeeks(windows: WeekWindow[], offset: number, now: Date): number[] {
  const monday = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  monday.setDate(monday.getDate() - (monday.getDay() + 6) % 7 + offset * 7);
  const nextMonday = new Date(monday);
  nextMonday.setDate(nextMonday.getDate() + 7);
  // Matching accepts adjacent UTC dates, which can span almost two whole days.
  const start = monday.getTime() - 2 * 86_400_000;
  const end = nextMonday.getTime() + 2 * 86_400_000;
  const weeks = new Set<number>();
  for (const window of windows) {
    const from = Date.parse(window.start);
    const to = Date.parse(window.end);
    if (!Number.isInteger(window.week) || !Number.isFinite(from) || !Number.isFinite(to) || to < from) {
      throw new Error("Gameintel returned an invalid week calendar.");
    }
    if (from < end && to >= start) weeks.add(window.week);
  }
  return [...weeks];
}
