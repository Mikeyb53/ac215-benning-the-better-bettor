// The orchestrator API, as the frontend sees it. Every call goes to /api/..., which the Vite dev
// server (vite.config.ts) or nginx (nginx.conf) forwards to the orchestrator, so the browser never
// talks to another origin. The shapes below mirror the orchestrator's responses (see /docs).
import { readEvents } from "./sse";
import { SubscriberAccessError } from "./subscriberApi";

export type Odds = {
  provider: string | null;
  as_of: string;
  home_spread: number;
  home_moneyline: number | null;
  away_moneyline: number | null;
};

export type BettingAnalysis = {
  predicted_margin_home: number;
  /** Std dev of the final margin around the prediction: the curve behind the win chances. */
  margin_sd: number;
  spread: { home_spread: number; edge_points: number; pick: string; pick_line: number; cover_prob: number;
    "expected_value_per_$1": number };
  model_home_win_prob: number;
  moneyline: null | { market_home_win_prob_no_vig: number; market_away_win_prob_no_vig: number; pick: string;
    price: number; win_prob: number; "expected_value_per_$1": number };
};

export type Game = {
  game_id: number;
  home_team: string;
  away_team: string;
  start_date: string | null;
  neutral_site: boolean;
  completed: boolean;
  odds: Odds | null;
  predicted_score: Record<string, number>;
  predicted_range_50: Record<string, [number, number]>;
  betting_analysis: BettingAnalysis | null;
  /** [primary, alternate] as #rrggbb, from CFBD; null when unknown. */
  home_colors?: [string, string] | null;
  away_colors?: [string, string] | null;
};

export type Opportunity = {
  game_id: number;
  home_team: string;
  away_team: string;
  matchup: string;
  start_date: string | null;
  market: "spread" | "moneyline";
  pick: string;
  line: number | null;
  price: number;
  win_prob: number;
  "expected_value_per_$1": number;
  edge_points: number;
  caution: boolean;
  rank: number;
};

export type Week = {
  season: number;
  week: number;
  games: Game[];
  opportunities: Opportunity[];
  skipped: unknown[];
};
export type WeekWindow = { week: number; start: string; end: string };

export type Status = { access_code_required: boolean; paper_mode: boolean; uncalibrated?: boolean;
  settings?: { model_weight?: number } };

/** The server asked for the access code (HTTP 401): the page should ask the user for it. */
export class AccessCodeError extends Error {}

/** Anything else that went wrong, with a message the page can show as is. */
export class ApiError extends Error {}

const CODE_KEY = "bettor-access-code";

export function getAccessCode(): string {
  try {
    return sessionStorage.getItem(CODE_KEY) ?? "";
  } catch {
    return "";
  }
}

export function setAccessCode(code: string): void {
  try {
    sessionStorage.setItem(CODE_KEY, code);
  } catch {
    // Private windows can block storage; the code then lasts only until the next page load.
  }
}

/** Sends the request and checks the status; the caller reads the body (JSON, or a stream). */
async function send(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  const code = getAccessCode();
  if (code) headers.set("X-Access-Code", code);
  if (init.body) headers.set("Content-Type", "application/json");

  let response: Response;
  try {
    response = await fetch(`/api${path}`, { ...init, headers });
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw new ApiError("Can't reach the Better Bettor API. Check your connection and try again.");
  }
  if ((response.status === 401 || response.status === 403) && headers.has("Authorization")) {
    throw new SubscriberAccessError("Subscriber access expired or is no longer approved. Log in again.");
  }
  if (response.status === 401) throw new AccessCodeError("That access code isn't right.");
  if (!response.ok) {
    let detail = "";
    try {
      detail = (await response.json()).detail ?? "";
    } catch {
      // Not JSON: fall back to the generic message.
    }
    throw new ApiError(typeof detail === "string" && detail ? detail : `The API returned an error (${response.status}).`);
  }
  return response;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  return (await (await send(path, init)).json()) as T;
}

export type NewsItem = { date: string; title: string; url: string; snippet: string };

/** The `matchup` event of /predict/stream: the numbers, shown before the analysis arrives. */
export type Matchup = {
  predicted_score: Record<string, number>;
  predicted_range_50: Record<string, [number, number] | null>;
  odds: Odds & { neutral_site?: boolean };
  betting_analysis: BettingAnalysis;
  coach_topics: string[];
  news: Record<string, NewsItem[]>;
  context: string;
};

export type Turn = { role: "user" | "assistant"; content: string };

/** What a streaming call reports as it goes. */
export type StreamHandlers = {
  onMatchup?: (m: Matchup) => void;
  onText: (text: string) => void;
  onError: (message: string) => void;
};

async function stream(path: string, body: unknown, handlers: StreamHandlers, signal?: AbortSignal) {
  const response = await send(path, { method: "POST", body: JSON.stringify(body), signal });
  await readEvents(response, ({ event, data }) => {
    if (event === "matchup") handlers.onMatchup?.(data as Matchup);
    else if (event === "delta") handlers.onText((data as { text: string }).text);
    else if (event === "error") handlers.onError((data as { message: string }).message);
  });
}

export type SizingSettings = {
  bankroll: number;
  kelly_multiplier: number;
  max_bet_pct: number;
  max_total_pct: number;
};

export type StakedBet = Opportunity & { stake: number; to_win: number; expected_profit: number };

/** The /allocate response: suggested stakes plus a simulated summary of the week. */
export type Allocation = {
  bankroll: number;
  settings: Omit<SizingSettings, "bankroll"> & { include_caution: boolean };
  bets: StakedBet[];
  total_staked: number;
  pct_of_bankroll: number;
  expected_profit: number;
  prob_losing_week?: number;
  profit_10th_percentile?: number;
  profit_90th_percentile?: number;
};

export type LockResult = { path: string; bets: number; total_staked: number; excluded_started: unknown[] };

export type BetStats = {
  record: { win: number; loss: number; push: number; pending: number };
  staked: number;
  pending_staked: number;
  profit: number;
  roi: number | null;
  beat_closing_line_pct: number | null;
};

export type ModelStats = { games: number; model_mae: number | null; market_mae: number | null; ats_win_pct: number | null };

export type WeekRecord =
  | { week: number; graded: false; bets: number; total_staked: number }
  | ({ week: number; graded: true; complete: boolean; model: ModelStats } & BetStats);

/** /performance and /grade: every locked week of the season, plus totals over what's graded. */
export type Performance = { season: number; weeks: WeekRecord[]; totals: BetStats & { model: ModelStats } };

export const api = {
  status: () => request<Status>("/status"),
  teamColors: (season: number) => request<unknown>(`/team-colors?season=${encodeURIComponent(season)}`),
  /** Suggested stakes for the chosen bets; free and saves nothing. Caution bets the user picked count. */
  allocate: (opportunities: Opportunity[], settings: SizingSettings) =>
    request<Allocation>("/allocate", { method: "POST", body: JSON.stringify({ ...settings, opportunities, include_caution: true }) }),
  /** Saves the plan for good. A week can be locked only once (409 after that). */
  lock: (week: Week, allocation: Allocation) =>
    request<LockResult>("/lock", { method: "POST", body: JSON.stringify({ week, allocation }) }),
  /** The season's record so far; reads only. */
  performance: (season: number) => request<Performance>(`/performance?season=${season}`),
  /** Grades every locked week that isn't final yet, then returns the updated record. */
  grade: (season: number) => request<Performance>("/grade", { method: "POST", body: JSON.stringify({ season }) }),
  week: (season: number, week?: number, refresh = false, credential?: string) =>
    request<Week>("/week", { method: "POST", body: JSON.stringify({ season, week: week ?? null, refresh }), cache: "no-store",
      ...(credential && !refresh ? { headers: { Authorization: `Bearer ${credential}` } } : {}) }),
  weekWindows: (season: number, credential?: string) =>
    request<{ season: number; windows: WeekWindow[] }>(`/week-windows?season=${encodeURIComponent(season)}`,
      { cache: "no-store", ...(credential ? { headers: { Authorization: `Bearer ${credential}` } } : {}) }),
  /** The game's numbers (onMatchup), then the coach's analysis piece by piece (onText). */
  predictStream: (home: string, away: string, season: number, handlers: StreamHandlers, signal?: AbortSignal) =>
    stream("/predict/stream", { home_team: home, away_team: away, season }, handlers, signal),
  /** A follow-up answer, piece by piece. `history` starts with the analysis. */
  ask: (context: string, history: Turn[], question: string, handlers: StreamHandlers, signal?: AbortSignal) =>
    stream("/ask", { context, history, question }, handlers, signal),
};
