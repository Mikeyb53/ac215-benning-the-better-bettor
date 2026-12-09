export type Contest = {
  game_id?: string;
  canonical_contest_id?: string;
  home_team: string;
  away_team: string;
  commence_time: string;
  mapping_status?: string;
};

export type UpcomingGame = Contest & {
  game_id: string;
  display_commence_time?: string;
  schedule_observed_at?: string | null;
  schedule_source_game_id?: string | null;
  schedule_conflict?: boolean;
  game_status?: "scheduled" | "started";
};

export type OutcomeProbabilities = { home: number; away: number; push: number };
export type SavedProbability =
  | { kind: "outcomes"; values: OutcomeProbabilities; conditionalOnNoPush?: boolean }
  | { kind: "partial"; side: "home" | "away"; probability: number; continuousApproximation?: boolean };
export type SavedProjection = { home_points: number; away_points: number };
export type ComparisonSnapshot = {
  contest_id: string;
  gi: { prediction: SavedProjection | null; moneyline: SavedProbability | null; spread: Record<string, SavedProbability | null> };
  mi: { prediction: SavedProjection | null; moneyline: SavedProbability | null; spread: Record<string, SavedProbability | null> };
  mi_as_of: string | null;
};

export type Quote = {
  snapshot_id?: number | string;
  bookmaker_key: string;
  bookmaker_title?: string | null;
  snapshot_timestamp: string;
  home_spread: number | null;
  away_spread: number | null;
  home_spread_price?: number | null;
  away_spread_price?: number | null;
  home_h2h_price: number | null;
  away_h2h_price: number | null;
  freshness?: string;
  research_cover_probability?: OutcomeProbabilities | null;
};

export type ScenarioRow = {
  key: string;
  canonical_contest_id: string;
  market: string;
  quote: Quote;
  model_pick: "home" | "away" | null;
  model_price: number | null;
  baseline_pick: "home" | "away" | null;
  baseline_label: string;
  agreement: string;
  freshness: string;
  no_wager_reason: string | null;
  conditional_net: { win: string | null; loss: string | null; push: string | null };
  model_actual?: string;
  model_net?: string | null;
  wager_pick?: "home" | "away";
  wager_price?: number;
  wager_actual?: string;
  wager_net?: string | null;
  actual_availability_reason?: string;
  result_identity_method?: string | null;
  result_provenance?: {
    completed?: boolean;
    home_score?: number | null;
    away_score?: number | null;
    mapping_status?: string | null;
    identity_mapping_status?: string | null;
  } | null;
};

export type Totals = {
  model_stake: number;
  model_settled_rows: number;
  model_net: string | null;
  wager_stake?: number;
  wager_settled_rows?: number;
  wager_net?: string | null;
};

export type Preview = {
  preview_id: string;
  expires_at: string;
  notice: string;
  contests: Record<string, {
    game: Contest; no_quote_reason?: string;
    projection?: { forecast: { home_points: number; away_points: number; home_margin: number } | null };
    comparison_snapshot?: ComparisonSnapshot;
  }>;
  rows: ScenarioRow[];
  summary: { all: Totals };
  pagination: { next_offset: number | null; total_contests: number };
};

export type PlanSummary = {
  plan_id: string;
  name: string;
  created_at: string;
  summary: { all: Totals };
};

export type Plan = PlanSummary & {
  payload: Preview;
  results_as_of?: string;
  results_policy?: string;
  result_summary?: { all: Totals };
};

export type GamedayDetail = {
  game: Contest;
  as_of: string;
  forecast: {
    status: string;
    reason?: string;
    message?: string;
    prediction?: { home_points: number; away_points: number; home_margin: number };
    probability_note?: string;
    research_probability?: {
      status: "research_only";
      method: string;
      calibration_games: number;
      moneyline: OutcomeProbabilities | null;
      warning: string;
    };
  };
  quotes: Quote[];
  warnings: string[];
};

export class SubscriberAccessError extends Error {}

export class SubscriberRequestError extends Error {
  constructor(message: string, public readonly status: number) {
    super(message);
  }
}

export async function subscriberRequest<T>(credential: string, path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api/subscriber/${path}`, {
      method: body === undefined ? "GET" : "POST",
      headers: {
        Authorization: `Bearer ${credential}`,
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
      cache: "no-store",
      signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new Error("Can't reach the subscriber service. Check your connection and try again.");
  }
  if (response.status === 401 || response.status === 403) {
    throw new SubscriberAccessError("Subscriber access expired or is no longer approved. Log in again.");
  }
  if (!response.ok) {
    const error: { detail?: unknown } = await response.json();
    throw new SubscriberRequestError(typeof error.detail === "string" ? error.detail : `Subscriber request failed (${response.status}).`, response.status);
  }
  return response.json();
}
