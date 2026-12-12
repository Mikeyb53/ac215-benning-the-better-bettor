export const injuryStatuses = ["out", "doubtful", "questionable", "probable", "available", "unknown"] as const;
export type InjuryStatus = typeof injuryStatuses[number];
export type PlayerFilters = { player: string; team: string; status: InjuryStatus | "" };
export type InjuryReport = {
  signal_id: string;
  player_name: string;
  team_name: string | null;
  status_normalized: InjuryStatus;
  confidence: string;
  claim_state: string;
  observed_at: string;
  affected_game_date: string | null;
  evidence_quote: string;
  source_url: string;
  title: string;
  warnings: string[];
};
export type InjuryListing = {
  items: InjuryReport[];
  has_more: boolean;
  notice: string;
  schedule: string;
};

function isReport(value: unknown): value is InjuryReport {
  if (!value || typeof value !== "object") return false;
  const item = value as Record<string, unknown>;
  return ["signal_id", "player_name", "confidence", "claim_state", "observed_at",
    "evidence_quote", "source_url", "title"].every((key) => typeof item[key] === "string")
    && (item.team_name === null || typeof item.team_name === "string")
    && (item.affected_game_date === null || typeof item.affected_game_date === "string")
    && injuryStatuses.some((status) => status === item.status_normalized)
    && Array.isArray(item.warnings) && item.warnings.every((warning) => typeof warning === "string")
    && Number.isFinite(Date.parse(String(item.observed_at)));
}

export async function playerintelRequest(filters: PlayerFilters, offset: number, signal: AbortSignal): Promise<InjuryListing> {
  const params = new URLSearchParams({ limit: "25", offset: String(offset) });
  for (const [key, value] of Object.entries(filters)) if (value.trim()) params.set(key, value.trim());
  let response: Response;
  try {
    response = await fetch(`/api/playerintel/injuries?${params}`, { signal, cache: "no-store" });
  } catch (error) {
    if (signal.aborted) throw error;
    throw new Error("Can't reach PlayerIntel. Check your connection and try again.");
  }
  if (!response.ok) throw new Error(`PlayerIntel is unavailable (HTTP ${response.status}). Please retry.`);
  let payload: unknown;
  try {
    payload = await response.json();
  } catch (error) {
    if (signal.aborted) throw error;
    throw new Error("PlayerIntel returned an invalid report listing.");
  }
  if (!payload || typeof payload !== "object") throw new Error("PlayerIntel returned an invalid report listing.");
  const listing = payload as Record<string, unknown>;
  if (!Array.isArray(listing.items) || !listing.items.every(isReport)
    || typeof listing.has_more !== "boolean" || typeof listing.notice !== "string"
    || typeof listing.schedule !== "string") {
    throw new Error("PlayerIntel returned an invalid report listing.");
  }
  for (const item of listing.items) {
    let source: URL;
    try {
      source = new URL(item.source_url);
    } catch {
      throw new Error("An invalid source link was returned. Please report this issue.");
    }
    if (source.protocol !== "https:" || source.username || source.password
      || !["collegefootballnews.com", "www.collegefootballnews.com"].includes(source.hostname)) {
      throw new Error("An invalid source link was returned. Please report this issue.");
    }
  }
  return { items: listing.items, has_more: listing.has_more, notice: listing.notice, schedule: listing.schedule };
}
