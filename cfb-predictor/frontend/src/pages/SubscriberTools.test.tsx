import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../api";
import { Gamehut, Gameplan, Gametime } from "./SubscriberTools";
import { SessionContext, type SessionContextValue } from "../useSubscriberSession";
import type { Plan, Preview, UpcomingGame } from "../subscriberApi";

const session = {
  subscriber_id: "subscriber-one", display_name: "subscriber", credential: "user-token",
  session_expires_at: Math.floor(Date.now() / 1000) + 3600,
};
const context: SessionContextValue = { session, expired: false, start: vi.fn(), signOut: vi.fn() };
const game = { game_id: "game-1", home_team: "Home U", away_team: "Away U", commence_time: "2026-12-01T18:00:00Z" };
const analysis = {
  game, as_of: "2026-11-26T12:10:00Z",
  forecast: { status: "available", prediction: { away_points: 17.2, home_points: 28.5, home_margin: 11.3 },
    research_probability: { status: "research_only", moneyline: { away: 0.38, home: 0.60, push: 0.02 } } },
  warnings: ["Educational analysis only."],
  quotes: [
    { bookmaker_key: "old", snapshot_timestamp: "2026-11-26T12:00:00Z", home_spread: -4, away_spread: 4, home_h2h_price: -150, away_h2h_price: 130, freshness: "stale" },
    { bookmaker_key: "new", bookmaker_title: "New Book", snapshot_timestamp: "2026-11-26T12:05:00Z", home_spread: -3, away_spread: 3, home_spread_price: -115, away_spread_price: 105, home_h2h_price: -135, away_h2h_price: 115, freshness: "fresh",
      research_cover_probability: { away: 0.30, home: 0.60, push: 0.10 } },
  ],
};
const totals = { model_stake: 1, model_settled_rows: 0, model_net: null };
const preview: Preview = {
  preview_id: "preview-1", expires_at: "2026-12-01T17:00:00Z", notice: "Paper only; not statistical EV.",
  contests: { canonical: { game } }, summary: { all: totals },
  pagination: { next_offset: null, total_contests: 1 },
  rows: [{
    key: "row-one", canonical_contest_id: "canonical", market: "moneyline",
    quote: { bookmaker_key: "book", snapshot_timestamp: "2026-11-26T12:00:00Z", home_spread: null, away_spread: null, home_h2h_price: -110, away_h2h_price: 100 },
    model_pick: "home", model_price: -110, baseline_pick: "home", baseline_label: "Moneyline favorite",
    agreement: "agreement", freshness: "stale", no_wager_reason: null,
    conditional_net: { win: "0.909", loss: "-1", push: null },
  }],
};
const plan: Plan = { plan_id: "plan-one", name: "My experiment", created_at: "2026-11-26T12:00:00Z", summary: { all: totals }, payload: preview };
const giGame = (item: typeof game) => ({ ...item, start_date: item.commence_time,
  predicted_score: { [item.home_team]: 27, [item.away_team]: 19 }, betting_analysis: { model_home_win_prob: 0.6 } });
const gameplanQuote = { ...preview.rows[0].quote, home_spread: -3, away_spread: 3, home_spread_price: -110, away_spread_price: -110 };

function renderTools(path: string, value = context) {
  if (path === "/gameday" && !vi.isMockFunction(api.teamColors)) {
    vi.spyOn(api, "teamColors").mockResolvedValue({ teams: {} });
  }
  return render(<SessionContext.Provider value={value}><MemoryRouter initialEntries={[path]}>
    <Routes>
      <Route path="/gameday" element={<Gametime />} />
      <Route path="/gameplan" element={<Gameplan />} />
      <Route path="/gamehut" element={<Gamehut />} />
    </Routes>
  </MemoryRouter></SessionContext.Provider>);
}
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); sessionStorage.clear(); });

it("aligns a reversed GameIntel forecast and App State alias to market teams", async () => {
  const commence = new Date();
  const kickoff = commence.toISOString();
  const northTexas = { ...game, game_id: "buffalo", away_team: "North Texas", home_team: "Buffalo", commence_time: kickoff };
  const appState = { ...game, game_id: "app-state", away_team: "Appalachian State Mountaineers",
    home_team: "Oregon", commence_time: kickoff };
  const intel = [
    { ...giGame(northTexas), game_id: 1, home_team: "North Texas", away_team: "Buffalo",
      predicted_score: { "North Texas": 27, Buffalo: 19 }, home_colors: ["#008000", "#ffffff"],
      away_colors: ["#0000ff", "#ffffff"],
      betting_analysis: { predicted_margin_home: 8, margin_sd: 15, model_home_win_prob: 0.7,
        spread: { home_spread: -3, edge_points: 5, pick: "North Texas", pick_line: -3, cover_prob: 0.6, "expected_value_per_$1": 0.1 },
        moneyline: null } },
    { ...giGame(appState), game_id: 2, away_team: "App State",
      predicted_score: { "App State": 21, Oregon: 28 } },
  ];
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false, settings: { model_weight: 0.5 } }));
    if (url === "/api/week") return new Response(JSON.stringify({ week: 15, games: intel }));
    if (url.includes("gameday/games?")) return new Response(JSON.stringify({ items: [northTexas, appState] }));
    if (url.includes("odds-history")) return new Response(JSON.stringify({ items: [], as_of: kickoff, next_offset: null, truncated: false }));
    return new Response(JSON.stringify(analysis));
  }));
  renderTools("/gameday");
  const card = await screen.findByRole("article", { name: "North Texas at Buffalo" });
  await userEvent.click(within(card).getByRole("button", { name: "Expand North Texas at Buffalo" }));
  const comparison = within(card).getByRole("region", { name: "Moneyline comparison" });
  expect(await within(comparison).findByText("27.0 / 19.0")).toBeInTheDocument();
  expect(within(card).getByRole("img", { name: /Moneyline: / })).toHaveAccessibleDescription(/Mike: North Texas 70%, Buffalo 30%/);
  await userEvent.click(within(card).getByRole("button", { name: "View analysis" }));
  expect(within(card).getByRole("region", { name: "Game analysis" })).toHaveTextContent(
    "Gameintel lists Buffalo at North Texas; scores are aligned to the market home and away teams without recalculating the forecast.",
  );
  const alias = screen.getByRole("article", { name: "Appalachian State Mountaineers at Oregon" });
  await userEvent.click(within(alias).getByRole("button", { name: "Expand Appalachian State Mountaineers at Oregon" }));
  expect(await within(within(alias).getByRole("region", { name: "Moneyline comparison" })).findByText("21.0 / 28.0")).toBeInTheDocument();
});

it("loads and caches both GameIntel slates overlapping a future calendar tab", async () => {
  const now = new Date();
  const monday = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  monday.setDate(monday.getDate() - (monday.getDay() + 6) % 7 + 7);
  const firstTime = new Date(monday);
  firstTime.setHours(12);
  const secondTime = new Date(firstTime);
  secondTime.setDate(secondTime.getDate() + 5);
  const first = { ...game, game_id: "bowl-one", away_team: "Navy", home_team: "Army", commence_time: firstTime.toISOString() };
  const second = { ...game, game_id: "bowl-two", away_team: "Texas", home_team: "Oregon", commence_time: secondTime.toISOString() };
  const middle = new Date(firstTime);
  middle.setDate(middle.getDate() + 3);
  const start = new Date(firstTime);
  start.setDate(start.getDate() - 3);
  const end = new Date(secondTime);
  end.setDate(end.getDate() + 3);
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false }));
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ season: 2026, windows: [
      { week: 21, start: start.toISOString(), end: middle.toISOString() },
      { week: 22, start: middle.toISOString(), end: end.toISOString() },
    ] }));
    if (url === "/api/week") {
      const { week } = JSON.parse(String(init?.body));
      const games = week === 21 ? [{ ...giGame(first), game_id: 21 }]
        : week === 22 ? [{ ...giGame(second), game_id: 22 }] : [];
      return new Response(JSON.stringify({ week: week ?? 15, games }));
    }
    if (url.includes("gameday/games?")) return new Response(JSON.stringify({ items: [first, second] }));
    return new Response(JSON.stringify(analysis));
  });
  vi.stubGlobal("fetch", fetcher);
  renderTools("/gameday");
  await userEvent.click(await screen.findByRole("button", { name: "1+wk" }));
  for (const name of ["Navy at Army", "Texas at Oregon"]) {
    const card = await screen.findByRole("article", { name });
    await userEvent.click(within(card).getByRole("button", { name: `Expand ${name}` }));
    expect(await within(within(card).getByRole("region", { name: "Moneyline comparison" })).findByText("19.0 / 27.0")).toBeInTheDocument();
  }
  await userEvent.click(screen.getByRole("button", { name: "Upcoming" }));
  await userEvent.click(screen.getByRole("button", { name: "1+wk" }));
  await waitFor(() => expect(fetcher.mock.calls.filter(([url]) => url.startsWith("/api/week-windows"))).toHaveLength(1));
  const requests = fetcher.mock.calls.filter(([url]) => url === "/api/week").map(([, init]) => JSON.parse(String(init?.body)));
  expect(requests.filter(({ week }) => week === 21 || week === 22)).toEqual([
    { season: 2026, week: 21, refresh: false }, { season: 2026, week: 22, refresh: false },
  ]);
});

it("reports and retries a failed future GameIntel calendar request", async () => {
  const future = new Date();
  future.setDate(future.getDate() + 14);
  const next = { ...game, game_id: "future", commence_time: future.toISOString() };
  let attempts = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false }));
    if (url.startsWith("/api/week-windows")) {
      attempts++;
      if (attempts === 1) return new Response(JSON.stringify({ detail: "Calendar unavailable" }), { status: 502 });
      return new Response(JSON.stringify({ windows: [{ week: 21, start: "2000-01-01T00:00:00Z", end: "2100-01-01T00:00:00Z" }] }));
    }
    if (url === "/api/week") {
      const { week } = JSON.parse(String(init?.body));
      return new Response(JSON.stringify({ week: week ?? 15, games: week === 21 ? [{ ...giGame(next), game_id: 21 }] : [] }));
    }
    if (url.includes("gameday/games?")) return new Response(JSON.stringify({ items: [next] }));
    return new Response(JSON.stringify(analysis));
  }));
  renderTools("/gameday");
  await userEvent.click(await screen.findByRole("button", { name: "2+wk" }));
  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent("Calendar unavailable");
  await userEvent.click(within(alert).getByRole("button", { name: "Try again" }));
  const card = await screen.findByRole("article", { name: "Away U at Home U" });
  await userEvent.click(within(card).getByRole("button", { name: "Expand Away U at Home U" }));
  expect(await within(within(card).getByRole("region", { name: "Moneyline comparison" })).findByText("19.0 / 27.0")).toBeInTheDocument();
  expect(attempts).toBe(2);
});

it("resolves duplicate teams before search, preferring Gameintel in each tab", async () => {
  const now = new Date();
  const current = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 12);
  const next = new Date(current);
  next.setDate(next.getDate() + 7);
  const armyNavy = { ...game, game_id: "earlier", away_team: "Navy", home_team: "Army", commence_time: current.toISOString() };
  const navyArmy = { ...armyNavy, game_id: "matched", away_team: "Army", home_team: "Navy",
    commence_time: new Date(current.getTime() + 3600000).toISOString() };
  const conflicting = { ...armyNavy, game_id: "other", away_team: "Other" };
  const nextWeek = { ...armyNavy, game_id: "next", commence_time: next.toISOString() };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false }));
    if (url === "/api/week") return new Response(JSON.stringify({ week: 13, games: [giGame(navyArmy)] }));
    if (url.includes("gameday/games?")) return new Response(JSON.stringify({ items: [armyNavy, navyArmy, conflicting, nextWeek] }));
    return new Response(JSON.stringify(analysis));
  }));
  renderTools("/gameday");
  await waitFor(() => expect(screen.getByRole("article", { name: "Army at Navy" })).toBeInTheDocument());
  expect(screen.queryByRole("article", { name: "Navy at Army" })).not.toBeInTheDocument();
  expect(within(screen.getByRole("region", { name: "Gametime notes" })).getByText(/2 games are hidden/)).toBeInTheDocument();
  await userEvent.type(screen.getByLabelText("Search teams"), "Other");
  expect(screen.getByText("No teams match your search in this tab.")).toBeInTheDocument();
  await userEvent.clear(screen.getByLabelText("Search teams"));
  await userEvent.click(screen.getByRole("button", { name: "1+wk" }));
  expect(screen.getByRole("article", { name: "Navy at Army" })).toBeInTheDocument();
});

it("keeps the earliest conflicting started game when Gameintel requires an access code", async () => {
  const now = new Date();
  const kickoff = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 12);
  const earliest = { ...game, game_id: "early", home_team: "Army", away_team: "Navy",
    commence_time: kickoff.toISOString(), game_status: "started" };
  const later = { ...earliest, game_id: "late", home_team: "Navy", away_team: "Army",
    commence_time: new Date(kickoff.getTime() + 3600000).toISOString() };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: true }));
    if (url.includes("gameday/games?")) return new Response(JSON.stringify({ items: [later, earliest] }));
    return new Response(JSON.stringify(analysis));
  }));
  renderTools("/gameday");
  await userEvent.click(await screen.findByRole("button", { name: "Started" }));
  expect(await screen.findByRole("article", { name: "Navy at Army" })).toBeInTheDocument();
  expect(screen.queryByRole("article", { name: "Army at Navy" })).not.toBeInTheDocument();
  expect(within(screen.getByRole("region", { name: "Gametime notes" })).getByText(/1 game is hidden/)).toBeInTheDocument();
});

it("loads every feed page and shows future week games with catalog helmet colors", async () => {
  const now = new Date();
  const nextMonday = new Date(now.getFullYear(), now.getMonth(), now.getDate() + (8 - now.getDay()) % 7);
  if (nextMonday <= now) nextMonday.setDate(nextMonday.getDate() + 7);
  const future = new Date(nextMonday);
  future.setDate(future.getDate() + 14);
  const last = { ...game, game_id: "future", away_team: "Away U Eagles", home_team: "Home U Wildcats",
    commence_time: future.toISOString() };
  vi.spyOn(api, "teamColors").mockResolvedValue({ teams: {
    "Away U": ["#00274c", "#ffcb05"], "Home U": ["#ba0c2f", "#ffffff"],
  } });
  const fetcher = vi.fn(async (url: string) => {
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: true }));
    if (url.includes("gameday/games?")) {
      const params = new URL(url, "http://localhost").searchParams;
      return new Response(JSON.stringify(params.has("offset")
        ? { items: [last], next_offset: null }
        : { items: [game], as_of: "2026-12-01T00:00:00Z", next_offset: 100 }));
    }
    return new Response(JSON.stringify(analysis));
  });
  vi.stubGlobal("fetch", fetcher);
  renderTools("/gameday");
  await userEvent.click(await screen.findByRole("button", { name: "3+wk" }));
  const card = await screen.findByRole("article", { name: "Away U Eagles at Home U Wildcats" });
  const heading = within(card).getByRole("heading", { name: "Away U Eagles at Home U Wildcats" });
  expect(Array.from(heading.querySelectorAll("svg g > path:first-child"), (path) => path.getAttribute("fill")))
    .toEqual(["#00274c", "#ba0c2f"]);
  expect(screen.getByRole("button", { name: "1+wk" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "2+wk" })).toBeInTheDocument();
  expect(fetcher.mock.calls.some(([url]) => url.includes("offset=100") && url.includes("as_of="))).toBe(true);
});

it("opens the shared askDilzafer chat on upcoming Gametime cards without waiting for analysis", async () => {
  const future = { ...game, commence_time: new Date(Date.now() + 86400000).toISOString() };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: true }));
    if (url.includes("gameday/games?")) return new Response(JSON.stringify({ items: [future] }));
    return new Response(JSON.stringify(analysis));
  }));
  renderTools("/gameday");
  await userEvent.click(await screen.findByRole("button", { name: "askDilzafer" }));
  const card = screen.getByRole("article", { name: "Away U at Home U" });
  const chat = screen.getByRole("region", { name: "askDilzafer for Away U at Home U" });
  expect(chat).toBeVisible();
  const legend = "Mike - GameIntel · Liwei - MarketIntel · Dilzafer - NewsAggregator";
  expect(screen.getAllByText(legend)).toHaveLength(1);
  expect(within(card).queryByText(legend)).not.toBeInTheDocument();
  expect(within(screen.getByRole("region", { name: "Gametime notes" })).queryByText(legend)).not.toBeInTheDocument();
  const compact = within(card).getByRole("group", { name: "Compact odds comparisons" });
  expect(compact.compareDocumentPosition(chat) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(screen.getByLabelText("Ask Dilzafer")).toBeVisible();
  await userEvent.type(screen.getByLabelText("Ask Dilzafer"), "Who wins?");
  await userEvent.click(within(card).getByRole("button", { name: "Expand Away U at Home U" }));
  const expanded = within(card).getByRole("group", { name: "Odds comparisons" });
  expect(expanded.compareDocumentPosition(chat) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(screen.getByLabelText("Ask Dilzafer")).toHaveValue("Who wins?");
  await userEvent.click(within(card).getByRole("button", { name: "Collapse Away U at Home U" }));
  expect(screen.getByLabelText("Ask Dilzafer")).toHaveValue("Who wins?");
  await userEvent.click(screen.getByRole("button", { name: "askDilzafer" }));
  expect(screen.queryByRole("region", { name: "askDilzafer for Away U at Home U" })).not.toBeInTheDocument();
});

it("defaults Gametime and chat to DraftKings while allowing a different bookmaker", async () => {
  const future = { ...game, commence_time: new Date(Date.now() + 86400000).toISOString() };
  const draftkings = { ...analysis.quotes[0], bookmaker_key: "draftkings", bookmaker_title: "DraftKings" };
  const fetcher = vi.fn(async (url: string, options?: RequestInit) => {
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: true }));
    if (url.includes("gameday/games?")) return new Response(JSON.stringify({ items: [future] }));
    if (url === "/api/subscriber/coach-analysis") return new Response(JSON.stringify({ detail: "Test response" }), { status: 503 });
    if (url.includes("odds-history")) return new Response(JSON.stringify({ items: [], as_of: analysis.as_of, next_offset: null, truncated: false }));
    expect(options?.cache).toBe("no-store");
    return new Response(JSON.stringify({ ...analysis, game: future, quotes: [draftkings, analysis.quotes[1]] }));
  });
  vi.stubGlobal("fetch", fetcher);
  renderTools("/gameday");
  const card = await screen.findByRole("article", { name: "Away U at Home U" });
  await userEvent.click(within(card).getByRole("button", { name: "Expand Away U at Home U" }));
  const books = await within(card).findByLabelText("Bookmakers");
  expect(books).toHaveValue("draftkings");
  expect(within(within(card).getByRole("region", { name: "Moneyline comparison" })).getByText("+130 / -150")).toBeInTheDocument();
  await userEvent.click(within(card).getByRole("button", { name: "askDilzafer" }));
  await userEvent.type(within(card).getByLabelText("Ask Dilzafer"), "Who wins?");
  await userEvent.click(within(card).getByRole("button", { name: "Ask Dilzafer" }));
  await waitFor(() => expect(fetcher.mock.calls.filter(([url]) => url === "/api/subscriber/coach-analysis")).toHaveLength(1));
  const first = fetcher.mock.calls.find(([url]) => url === "/api/subscriber/coach-analysis");
  expect(JSON.parse(String(first?.[1]?.body)).bookmaker_key).toBe("draftkings");
  await userEvent.selectOptions(books, "new");
  expect(books).toHaveValue("new");
  expect(within(within(card).getByRole("region", { name: "Moneyline comparison" })).getByText("+115 / -135")).toBeInTheDocument();
  await userEvent.click(within(card).getByRole("button", { name: "Ask Dilzafer" }));
  await waitFor(() => expect(fetcher.mock.calls.filter(([url]) => url === "/api/subscriber/coach-analysis")).toHaveLength(2));
  const calls = fetcher.mock.calls.filter(([url]) => url === "/api/subscriber/coach-analysis");
  expect(JSON.parse(String(calls[1][1]?.body)).bookmaker_key).toBe("new");
});

it("requires subscriber login without fetching staff APIs", () => {
  const fetcher = vi.fn();
  vi.stubGlobal("fetch", fetcher);
  renderTools("/gameday", { ...context, session: null });
  expect(screen.getByText("Log in to use Gametime")).toBeInTheDocument();
  expect(screen.getByText("Against all Odds")).toBeInTheDocument();
  expect(screen.getByText("Mike - GameIntel · Liwei - MarketIntel · Dilzafer - NewsAggregator"))
    .toHaveClass("ml-auto", "text-right");
  expect(screen.getByText("Pavlos - BookMaker · Raima - GameResult")).toHaveClass("ml-auto", "text-right");
  expect(fetcher).not.toHaveBeenCalled();
});

it.each([
  ["/gameplan", "Lock and Loaded"],
  ["/gamehut", "Game Rewind"],
])("shows the requested subtitle for %s", (path, subtitle) => {
  renderTools(path, { ...context, session: null });
  expect(screen.getByText(subtitle)).toBeInTheDocument();
  expect(screen.getByText("Mike - GameIntel · Liwei - MarketIntel · Dilzafer - NewsAggregator").parentElement)
    .toContainElement(screen.getByRole("heading", { name: path === "/gameplan" ? "Gameplan" : "Gamehut" }));
  expect(screen.getByText("Pavlos - BookMaker · Raima - GameResult").parentElement)
    .toContainElement(screen.getByText(subtitle));
  expect(screen.queryByText(/Paper scenarios only\. No wagers are placed/)).not.toBeInTheDocument();
});

it("loads subscriber Gameday and links a contest into Gameplan", async () => {
  const currentAnalysis = { ...analysis, quotes: [
    { ...analysis.quotes[0], home_spread_price: -110, away_spread_price: 100 },
    analysis.quotes[1],
  ] };
  const fetcher = vi.fn(async (url: string, options?: RequestInit) => {
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false, paper_mode: true, uncalibrated: true, settings: { model_weight: 0.5 } }));
    if (url === "/api/week") return new Response(JSON.stringify({ week: 13, games: [{
      home_team: "Home U", away_team: "Away U", start_date: game.commence_time,
      predicted_score: { "Home U": 27, "Away U": 19 },
      home_colors: ["#ba0c2f", "#ffffff"], away_colors: ["#00274c", "#ffffff"],
      betting_analysis: { model_home_win_prob: 0.64, margin_sd: 15, spread: { home_spread: -2.5, pick: "Home U", cover_prob: 0.58 } },
    }] }));
    if (url.includes("odds-history")) return new Response(JSON.stringify({
      items: currentAnalysis.quotes, as_of: "2026-11-26T12:10:00Z", next_offset: null, truncated: false,
    }));
    expect(options?.cache).toBe("no-store");
    return new Response(JSON.stringify(url.includes("?") ? { items: [game] } : currentAnalysis));
  });
  vi.stubGlobal("fetch", fetcher);
  renderTools("/gameday");
  expect(await screen.findByRole("heading", { name: "Away U at Home U" })).toBeInTheDocument();
  const card = screen.getByRole("article", { name: "Away U at Home U" });
  expect(card).toHaveClass("bg-card");
  const actions = within(card).getByRole("group", { name: "Game actions" });
  expect(within(actions).getByRole("button", { name: "View analysis" })).toHaveTextContent("");
  expect(within(actions).getByRole("link", { name: "Create paper plan" })).toHaveAttribute("href", "/gameplan?game=game-1");
  expect(within(actions).getByRole("button", { name: "Expand Away U at Home U" })).toHaveTextContent("");
  const compact = within(card).getByRole("group", { name: "Compact odds comparisons" });
  expect(within(compact).getByRole("region", { name: "Moneyline compact comparison" })).toBeVisible();
  expect(within(compact).getByRole("region", { name: "Spread compact comparison" })).toBeVisible();
  await waitFor(() => expect(within(compact).getByRole("img", { name: /Spread/ }))
    .toHaveAccessibleDescription(/Mike: Home U, Home U covers 58%, not cover 42% \(continuous approximation; pushes not modeled\)/));
  await userEvent.click(within(actions).getByRole("button", { name: "Expand Away U at Home U" }));
  expect(within(card).queryByRole("group", { name: "Compact odds comparisons" })).not.toBeInTheDocument();
  expect(within(card).queryByText(/Mike - Game Intelligence/)).not.toBeInTheDocument();
  const notes = screen.getByRole("region", { name: "Gametime notes" });
  expect(notes).toHaveTextContent("Odds are observed pregame snapshots, not executable prices.");
  expect(notes).toHaveTextContent("Gameintel is uncalibrated and experimental.");
  expect(card.compareDocumentPosition(notes) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(screen.queryByText("About Gameintel matches")).not.toBeInTheDocument();
  expect(notes).not.toHaveTextContent("Mike - Game Intelligence");
  expect(within(notes).getByText(/continuous outcomes and does not model pushes/)).toBeInTheDocument();
  expect(within(notes).getByText(/Edges connect agreeing sides/)).toBeInTheDocument();
  const comparisons = within(card).getByRole("group", { name: "Odds comparisons" });
  const moneyline = within(comparisons).getByRole("region", { name: "Moneyline comparison" });
  const spreadDiagram = within(comparisons).getByRole("region", { name: "Spread comparison" });
  expect(within(comparisons).getAllByRole("region")).toHaveLength(2);
  expect(moneyline.parentElement).toHaveClass("grid");
  expect(moneyline.parentElement).toHaveClass("md:grid-cols-2");
  expect(card.parentElement).not.toHaveClass("lg:grid-cols-2");
  expect(within(card).queryByText(/Projected scores:/)).not.toBeInTheDocument();
  expect(await within(moneyline).findByText("17.2 / 28.5")).toBeInTheDocument();
  expect(await within(moneyline).findByText("19.0 / 27.0")).toBeInTheDocument();
  expect(within(moneyline).getByText("+115 / -135")).toBeInTheDocument();
  expect(within(spreadDiagram).getByText("+8.0 / -8.0")).toBeInTheDocument();
  expect(within(spreadDiagram).getByText("Total: 46.0")).toBeInTheDocument();
  expect(within(spreadDiagram).getByText("+11.3 / -11.3")).toBeInTheDocument();
  expect(within(spreadDiagram).getByText("Total: 45.7")).toBeInTheDocument();
  expect(within(spreadDiagram).queryByText("17.2 / 28.5")).not.toBeInTheDocument();
  expect(within(spreadDiagram).getByText("+3 (+105) /")).toBeInTheDocument();
  expect(within(spreadDiagram).getByText("-3 (-115)")).toBeInTheDocument();
  expect(within(comparisons).getByLabelText("Bookmakers")).toBeInTheDocument();
  expect(within(card).getByRole("img", { name: "Moneyline: 3 agreement edges" })).toBeInTheDocument();
  expect(within(card).getByRole("img", { name: "Spread: 3 agreement edges" })).toBeInTheDocument();
  const mlDiagram = within(moneyline).getByRole("img");
  expect(mlDiagram).toHaveAccessibleDescription(/Liwei: Away U 38%, Home U 60%, push 2%/);
  expect(mlDiagram).toHaveAccessibleDescription(/Mike: Away U 36%, Home U 64%, push 0%/);
  expect(mlDiagram).toHaveAccessibleDescription(/Pavlos: Away U 45%, Home U 55%, push 0%/);
  const spreadImg = within(spreadDiagram).getByRole("img");
  expect(spreadImg).toHaveAccessibleDescription(/Mike: Home U covers 58%, not cover 42% \(continuous approximation; pushes not modeled\)/);
  expect(within(spreadImg).getByText("42%")).toBeInTheDocument();
  expect(spreadImg).toHaveAccessibleDescription(/Liwei: Away U 30%, Home U 60%, push 10%/);
  expect(spreadImg).toHaveAccessibleDescription(/Pavlos: Away U 48%, Home U 52%, conditional on no push/);
  expect(within(mlDiagram).getAllByText("38%")[0]).toHaveAttribute("fill", "#ffffff");
  expect(mlDiagram.querySelector('rect[fill="#00274c"]')).toBeInTheDocument();
  expect(mlDiagram.querySelector('rect[fill="#ba0c2f"]')).toBeInTheDocument();
  expect(within(card).queryByText(/New Book · fresh/)).not.toBeInTheDocument();
  await userEvent.selectOptions(within(card).getByLabelText("Bookmakers"), "old");
  expect(within(moneyline).getByText("+130 / -150")).toBeInTheDocument();
  expect(within(spreadDiagram).getByText("+4 (+100) /")).toBeInTheDocument();
  expect(mlDiagram).toHaveAccessibleDescription(/Pavlos: Away U 42%, Home U 58%/);
  expect(spreadImg).toHaveAccessibleDescription(/Mike: Home U covers 56%, not cover 44%/);
  expect(spreadImg).toHaveAccessibleDescription(/Pavlos: Away U 49%, Home U 51%, conditional on no push/);
  expect(within(card).queryByText(/old · stale/)).not.toBeInTheDocument();
  expect(within(card).queryByRole("region", { name: "Game analysis" })).not.toBeInTheDocument();
  const toggle = within(card).getByRole("button", { name: "View analysis" });
  await userEvent.click(toggle);
  expect(within(card).getByRole("img", { name: "Moneyline: 3 agreement edges" })).toBeInTheDocument();
  expect(within(card).getByRole("img", { name: "Spread: 3 agreement edges" })).toBeInTheDocument();
  expect(within(card).queryByText(/Mike: Home U · MI:/)).not.toBeInTheDocument();
  expect(notes).toHaveTextContent("Educational analysis only.");
  expect(within(card).getByRole("region", { name: "Game analysis" })).toHaveTextContent("old");
  expect(within(card).getByRole("region", { name: "Game analysis" })).toHaveTextContent("stale");
  expect(await within(card).findByRole("img", { name: "Moneyline implied probability over time" })).toBeInTheDocument();
  expect(within(card).getByText("Current Mike home (blended): 55.8% (long dashed)")).toBeInTheDocument();
  await userEvent.selectOptions(within(card).getByLabelText("Bookmakers"), "new");
  expect(spreadImg).toHaveAccessibleDescription(/Mike: Home U covers 58%, not cover 42%/);
  expect(within(card).getByText("Current Mike home (blended): 57.7% (long dashed)")).toBeInTheDocument();
  expect(within(card).getByRole("button", { name: "Close analysis" })).toHaveAttribute("aria-expanded", "true");
  await userEvent.click(within(card).getByRole("button", { name: "Close analysis" }));
  expect(within(card).queryByRole("region", { name: "Game analysis" })).not.toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Create paper plan" })).toHaveAttribute("href", "/gameplan?game=game-1");
  const [url, options] = fetcher.mock.calls.find(([url]) => url.includes("gameday/games?"))!;
  expect(url).toBe("/api/subscriber/gameday/games?limit=100");
  expect(new Headers(options?.headers).get("Authorization")).toBe("Bearer user-token");
});

it("shows model spreads in away/home order and handles tied and missing scores", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false }));
    if (url === "/api/week") return new Response(JSON.stringify({ week: 13, games: [{
      home_team: "Home U", away_team: "Away U", start_date: game.commence_time,
      predicted_score: { "Home U": 20, "Away U": 30 },
    }] }));
    return new Response(JSON.stringify(url.includes("?") ? { items: [game] } : {
      ...analysis, forecast: { status: "available", prediction: { away_points: 21, home_points: 21 } },
    }));
  }));
  renderTools("/gameday");
  const card = await screen.findByRole("article", { name: "Away U at Home U" });
  await userEvent.click(within(card).getByRole("button", { name: "Expand Away U at Home U" }));
  const spread = within(card).getByRole("region", { name: "Spread comparison" });
  expect(await within(spread).findByText("-10.0 / +10.0")).toBeInTheDocument();
  expect(within(spread).getByText("Total: 50.0")).toBeInTheDocument();
  expect(within(spread).getByText("0.0 / 0.0")).toBeInTheDocument();
  expect(within(spread).getByText("Total: 42.0")).toBeInTheDocument();
});

it("hides games when two model scores are unavailable", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false }));
    if (url === "/api/week") return new Response(JSON.stringify({ week: 13, games: [{
      home_team: "Home U", away_team: "Away U", start_date: game.commence_time,
      predicted_score: { "Home U": 27 },
    }] }));
    return new Response(JSON.stringify(url.includes("?") ? { items: [game] } : {
      ...analysis, forecast: { status: "available", prediction: { away_points: null, home_points: 21 } },
    }));
  }));
  renderTools("/gameday");
  expect(await screen.findByText("No games to show: all matching games have two or more undecided picks in a comparison.")).toBeInTheDocument();
  expect(screen.queryByRole("article")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Next games" })).not.toBeInTheDocument();
});

it("shows the matched Gameintel names when market names include mascots", async () => {
  const marketGame = { ...game, away_team: "Away U Eagles", home_team: "Home U Wildcats" };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false }));
    if (url === "/api/week") return new Response(JSON.stringify({ week: 13, games: [{
      home_team: "Home U", away_team: "Away U", start_date: game.commence_time,
      predicted_score: { "Home U": 27, "Away U": 19 },
      away_colors: ["#00274c", "#ffcb05"], home_colors: ["#ba0c2f", "#ffffff"],
    }] }));
    if (url.includes("odds-history")) return new Response(JSON.stringify({
      items: [], as_of: analysis.as_of, next_offset: null, truncated: false,
    }));
    return new Response(JSON.stringify(url.includes("?") ? { items: [marketGame] } : analysis));
  }));
  renderTools("/gameday");
  const card = await screen.findByRole("article", { name: "Away U Eagles at Home U Wildcats" });
  await userEvent.click(within(card).getByRole("button", { name: "Expand Away U Eagles at Home U Wildcats" }));
  const heading = await within(card).findByRole("heading", { name: "Away U at Home U" });
  const helmets = heading.querySelectorAll("svg");
  expect(helmets).toHaveLength(2);
  expect(helmets[0].querySelector("g > path:first-child")).toHaveAttribute("fill", "#00274c");
  expect(helmets[0].querySelector("g > path:nth-child(2)")).toHaveAttribute("stroke", "#ffcb05");
  expect(helmets[1].querySelector("g > path:first-child")).toHaveAttribute("fill", "#ba0c2f");
  expect(helmets[1].querySelector("g")).toHaveAttribute("transform", "translate(64 0) scale(-1 1)");
  expect(await within(within(card).getByRole("region", { name: "Moneyline comparison" })).findByText("19.0 / 27.0")).toBeInTheDocument();
  const diagram = await within(card).findByRole("img", { name: "Moneyline: 3 agreement edges" });
  expect(Array.from(diagram.querySelectorAll("g > svg[aria-hidden=true] > svg g > path:first-child"), (path) => path.getAttribute("fill")))
    .toEqual(["#ba0c2f", "#ba0c2f", "#ba0c2f"]);
  expect(within(diagram).getAllByText("Home U")).toHaveLength(3);
  expect(diagram).toHaveAccessibleDescription(/Liwei pick: Home U/);
  expect(within(diagram).queryByText("Home U Wildcats")).not.toBeInTheDocument();
  const spreadDiagram = within(card).getByRole("img", { name: "Spread: 3 agreement edges" });
  expect(spreadDiagram).toHaveAccessibleDescription(/Pavlos pick: Home U/);
  expect(Array.from(spreadDiagram.querySelectorAll("g > svg[aria-hidden=true] > svg g > path:first-child"), (path) => path.getAttribute("fill")))
    .toEqual(["#ba0c2f", "#ba0c2f", "#ba0c2f"]);
  expect(within(card).queryByText(/Unverified Gameintel name match/)).not.toBeInTheDocument();
  await userEvent.click(within(card).getByRole("button", { name: "View analysis" }));
  expect(within(card).getByText("Liwei contest: Away U Eagles at Home U Wildcats")).toBeInTheDocument();
  const notes = screen.getByRole("region", { name: "Gametime notes" });
  expect(within(notes).getByText("Unverified Gameintel name match: Away U at Home U")).not.toBeVisible();
  await userEvent.click(within(notes).getByText("Disclaimer"));
  expect(within(notes).getByText("Unverified Gameintel name match: Away U at Home U")).toBeVisible();
});

it("keeps MI contest names and neutral helmets without a unique Gameintel match", async () => {
  const marketGame = { ...game, away_team: "Away U Eagles", home_team: "Home U Wildcats" };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false }));
    if (url === "/api/week") return new Response(JSON.stringify({ week: 13, games: [] }));
    if (url.includes("odds-history")) return new Response(JSON.stringify({ items: [], as_of: analysis.as_of, next_offset: null, truncated: false }));
    return new Response(JSON.stringify(url.includes("?") ? { items: [marketGame] } : analysis));
  }));
  renderTools("/gameday");
  const card = await screen.findByRole("article", { name: "Away U Eagles at Home U Wildcats" });
  await userEvent.click(within(card).getByRole("button", { name: "Expand Away U Eagles at Home U Wildcats" }));
  expect(await within(card).findAllByText("No unique match")).toHaveLength(2);
  const heading = within(card).getByRole("heading", { name: "Away U Eagles at Home U Wildcats" });
  expect(Array.from(heading.querySelectorAll("svg g > path:first-child"), (path) => path.getAttribute("fill")))
    .toEqual(["#D9CDB9", "#D9CDB9"]);
  expect(within(card).getByRole("link", { name: "Create paper plan" })).toHaveAttribute("href", "/gameplan?game=game-1");
  await userEvent.click(within(card).getByRole("button", { name: "View analysis" }));
  expect(within(card).getByText("Liwei contest: Away U Eagles at Home U Wildcats")).toBeInTheDocument();
});

it("updates picks and edges in both panels when the bookmaker changes", async () => {
  const oppositeQuote = { ...analysis.quotes[0], home_h2h_price: 150, away_h2h_price: -130, home_spread: 4, away_spread: -4 };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false }));
    if (url === "/api/week") return new Response(JSON.stringify({ week: 13, games: [{
      home_team: "Home U", away_team: "Away U", start_date: game.commence_time,
      predicted_score: { "Home U": 27, "Away U": 19 },
    }] }));
    return new Response(JSON.stringify(url.includes("?") ? { items: [game] } : { ...analysis, quotes: [oppositeQuote, analysis.quotes[1]] }));
  }));
  renderTools("/gameday");
  const card = await screen.findByRole("article", { name: "Away U at Home U" });
  const heading = within(card).getByRole("heading", { name: "Away U at Home U" });
  expect(Array.from(heading.querySelectorAll("svg g > path:first-child"), (path) => path.getAttribute("fill")))
    .toEqual(["#D9CDB9", "#D9CDB9"]);
  await within(card).findByRole("img", { name: "Moneyline: 3 agreement edges" });
  await userEvent.click(within(card).getByRole("button", { name: "Expand Away U at Home U" }));
  await userEvent.selectOptions(within(card).getByLabelText("Bookmakers"), "old");
  expect(within(card).getByRole("img", { name: "Moneyline: 1 agreement edges" })).toHaveAccessibleDescription(/Pavlos pick: Away U/);
  expect(within(card).getByRole("img", { name: "Spread: 1 agreement edges" })).toHaveAccessibleDescription(/Pavlos pick: Away U/);
  await userEvent.click(within(card).getByRole("button", { name: "Collapse Away U at Home U" }));
  expect(within(card).getByRole("img", { name: "Moneyline: 1 agreement edges" })).toHaveAccessibleDescription(/Pavlos: Away U/);
  expect(within(card).getByRole("img", { name: "Spread: 1 agreement edges" })).toHaveAccessibleDescription(/Pavlos: Away U/);
});

it("offers calendar week tabs and loads only games in the selected tab", async () => {
  const now = new Date();
  const monday = new Date(now.getFullYear(), now.getMonth(), now.getDate() - (now.getDay() + 6) % 7, 12);
  const dateFor = (days: number) => new Date(monday.getFullYear(), monday.getMonth(), monday.getDate() + days, 12).toISOString();
  const current = { ...game, game_id: "current", commence_time: dateFor(0) };
  const future = { ...game, game_id: "future", home_team: "Future Home", away_team: "Future Away", commence_time: dateFor(8) };
  const later = { ...game, game_id: "later", home_team: "Later Home", away_team: "Later Away", commence_time: dateFor(15) };
  const data: Preview = { ...preview, contests: { current: { game: current }, future: { game: future }, later: { game: later } },
    rows: [current, future, later].map((item) => ({ ...preview.rows[0], key: item.game_id,
      canonical_contest_id: item.game_id, quote: gameplanQuote })) };
  const fetcher = vi.fn(async (url: string, options?: RequestInit) => {
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false }));
    if (url.includes("gameday/games?")) return new Response(JSON.stringify({ items: [current, future, later] }));
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [
      { week: 21, start: dateFor(5), end: dateFor(12) },
      { week: 22, start: dateFor(12), end: dateFor(19) },
    ] }));
    if (url === "/api/week") {
      const { week } = JSON.parse(String(options?.body));
      const items = week === 21 ? [future] : week === 22 ? [later] : [current];
      return new Response(JSON.stringify({ week: week ?? 15, games: items.map((item, index) => ({ ...giGame(item), game_id: week ?? index })) }));
    }
    if (url.endsWith("/preview")) return new Response(JSON.stringify(data));
    return new Response(JSON.stringify(analysis));
  });
  vi.stubGlobal("fetch", fetcher);
  renderTools("/gameplan");
  expect(await screen.findByRole("article", { name: "Away U at Home U" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "2+wk" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "1+wk" }));
  expect(await screen.findByRole("article", { name: "Future Away at Future Home" })).toBeInTheDocument();
  expect(screen.queryByRole("article", { name: "Away U at Home U" })).not.toBeInTheDocument();
  expect(screen.queryByRole("article", { name: "Later Away at Later Home" })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "2+wk" }));
  expect(await screen.findByRole("article", { name: "Later Away at Later Home" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "1+wk" }));
  await screen.findByRole("article", { name: "Future Away at Future Home" });
  expect(fetcher.mock.calls.filter(([url]) => url.startsWith("/api/week-windows"))).toHaveLength(1);
});

it.each(["/gameday", "/gameplan"])("loads overlapping current-week GameIntel slates for subscribers on %s", async (path) => {
  const now = new Date();
  const monday = new Date(now.getFullYear(), now.getMonth(), now.getDate() - (now.getDay() + 6) % 7, 12);
  const kickoff = monday.toISOString();
  const target = { ...game, commence_time: kickoff, mapping_status: "exact", canonical_contest_id: "canonical" };
  const data: Preview = { ...preview, contests: { canonical: { game: target } },
    rows: [{ ...preview.rows[0], quote: gameplanQuote }] };
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: true }));
    if (url.includes("gameday/games?")) return new Response(JSON.stringify({ items: [target] }));
    if (url.startsWith("/api/week-windows")) {
      expect(new Headers(init?.headers).get("Authorization")).toBe("Bearer user-token");
      return new Response(JSON.stringify({ windows: [{ week: 21,
        start: new Date(monday.getTime() - 86400000).toISOString(),
        end: new Date(monday.getTime() + 86400000).toISOString() }] }));
    }
    if (url === "/api/week") {
      expect(new Headers(init?.headers).get("Authorization")).toBe("Bearer user-token");
      const { week } = JSON.parse(String(init?.body));
      return new Response(JSON.stringify({ week: week ?? 15, games: week === 21 ? [{ ...giGame(target), game_id: 21 }] : [] }));
    }
    if (url.endsWith("/preview")) return new Response(JSON.stringify(data));
    return new Response(JSON.stringify({ ...analysis, game: { ...target, canonical_contest_id: "canonical" } }));
  });
  vi.stubGlobal("fetch", fetcher);
  renderTools(path);
  const card = await screen.findByRole("article", { name: "Away U at Home U" });
  if (path === "/gameday") {
    await waitFor(() => expect(within(card).getByRole("img", { name: /Moneyline: / }))
      .toHaveAccessibleDescription(/Mike: Home U/));
  } else {
    expect(await within(card).findByRole("group", { name: "Mike: Away U 40%, Home U 60%, push 0%" })).toBeInTheDocument();
  }
  expect(fetcher.mock.calls.filter(([url]) => url === "/api/week")
    .map(([, init]) => JSON.parse(String(init?.body)).week)).toEqual(expect.arrayContaining([null, 21]));
  expect(screen.queryByLabelText("Access code")).not.toBeInTheDocument();
});

it("opens only the exact game selected in Gametime, even without a Mike prediction", async () => {
  const now = new Date();
  const target = { ...game, game_id: "target", commence_time: now.toISOString(), mapping_status: "exact" };
  const other = { ...target, game_id: "other", away_team: "Other U" };
  const data: Preview = { ...preview, contests: { target: { game: target }, other: { game: other } },
    rows: [target, other].map((item) => ({ ...preview.rows[0], key: item.game_id,
      canonical_contest_id: item.game_id, quote: gameplanQuote })) };
  const fetcher = vi.fn(async (url: string, options?: RequestInit) => {
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false }));
    if (url.includes("gameday/games?")) return new Response(JSON.stringify({ items: [target, other] }));
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [
      { week: 15, start: "2000-01-01T00:00:00Z", end: "2100-01-01T00:00:00Z" },
    ] }));
    if (url === "/api/week") return new Response(JSON.stringify({ week: JSON.parse(String(options?.body)).week, games: [] }));
    if (url.endsWith("/preview")) return new Response(JSON.stringify(data));
    return new Response(JSON.stringify({ ...analysis, game: { ...target, canonical_contest_id: "target" } }));
  });
  vi.stubGlobal("fetch", fetcher);
  renderTools("/gameplan?game=target");
  expect(await screen.findByRole("article", { name: "Away U at Home U" })).toBeInTheDocument();
  expect(screen.queryByRole("article", { name: "Other U at Home U" })).not.toBeInTheDocument();
  expect(screen.queryByRole("group", { name: "Game week" })).not.toBeInTheDocument();
  await waitFor(() => expect(fetcher.mock.calls.some(([url]) => url.endsWith("/gameday/games/target"))).toBe(true));
  expect(fetcher.mock.calls.some(([url]) => url.endsWith("/gameday/games/other"))).toBe(false);
  expect(JSON.parse(String(fetcher.mock.calls.find(([url]) => url.endsWith("/preview"))?.[1]?.body))).toMatchObject({ team: "Home U" });
  expect(within(screen.getByRole("article", { name: "Away U at Home U" })).getByRole("option")).not.toBeDisabled();
});

it("reports and retries failure to load the Gameplan week feed", async () => {
  let attempts = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.includes("gameday/games?")) {
      attempts++;
      return attempts === 1 ? new Response(JSON.stringify({ detail: "Feed unavailable" }), { status: 503 })
        : new Response(JSON.stringify({ items: [] }));
    }
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false }));
    return new Response(JSON.stringify({ games: [] }));
  }));
  renderTools("/gameplan");
  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent("Feed unavailable");
  await userEvent.click(within(alert).getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("No games are available for this selection.")).toBeInTheDocument();
  expect(attempts).toBe(2);
});

it("previews and saves selected paper rows then shows Gamehut results", async () => {
  const calls: { url: string; body?: Record<string, unknown> }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, options?: RequestInit) => {
    const body = options?.body ? JSON.parse(String(options.body)) : undefined;
    calls.push({ url, body });
    if (url.endsWith("/preview")) return new Response(JSON.stringify({ ...preview, rows: [{ ...preview.rows[0], quote: gameplanQuote }] }));
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false }));
    if (url === "/api/week") return new Response(JSON.stringify({ games: [giGame(game)] }));
    if (url.includes("gameday/games/")) return new Response(JSON.stringify({ ...analysis, game: { ...game, canonical_contest_id: "canonical" } }));
    if (options?.method === "POST") return new Response(JSON.stringify(plan), { status: 201 });
    return new Response(JSON.stringify({
      ...plan, results_as_of: "2026-12-02T12:00:00Z",
      result_summary: { all: { ...totals, model_settled_rows: 1, model_net: "-1" } },
      payload: { ...preview, rows: [{ ...preview.rows[0], model_actual: "loss", model_net: "-1" }] },
    }));
  }));
  renderTools("/gameplan?team=Home%20U");
  await screen.findByText("Paper only; not statistical EV.");
  const saveButton = screen.getByRole("button", { name: "Save paper plan for Away U at Home U" });
  expect(saveButton).toBeDisabled();
  await userEvent.click(screen.getByRole("checkbox", { name: "Moneyline: Away U · $1 paper" }));
  await userEvent.click(saveButton);
  await screen.findByText("Paper plan saved");
  expect(calls.find((call) => call.url.endsWith("/preview"))?.body).toMatchObject({ team: null, snapshot_mode: "latest", market: "all" });
  const savedCall = calls.find((call) => call.url.endsWith("/plans"));
  expect(savedCall?.body).toMatchObject({ preview_id: "preview-1", selections: [{ row_key: "row-one", side: "away" }] });
  expect(savedCall?.body?.name).toMatch(/^Away U at Home U \d{4}-\d{2}-\d{2}T/);
  expect(savedCall?.body?.idempotency_key).toEqual(expect.any(String));
  await userEvent.click(screen.getByRole("link", { name: "View in Gamehut" }));
  await userEvent.click(await screen.findByRole("button", { name: "Expand Away U at Home U" }));
  expect(within(await screen.findByRole("table", { name: "Saved paper results · frozen quotes" })).getByText("$-1.00")).toBeInTheDocument();
  expect(calls.some((call) => call.url === "/api/subscriber/gameplan/plans/plan-one/results")).toBe(true);
  const search = screen.getByRole("searchbox", { name: "Find a team" });
  await userEvent.type(search, "other");
  expect(screen.getByText("No teams match your search in this saved plan.")).toBeInTheDocument();
  expect(screen.queryByRole("article", { name: "Away U at Home U" })).not.toBeInTheDocument();
  await userEvent.clear(search);
  expect(screen.getByRole("article", { name: "Away U at Home U" })).toBeInTheDocument();
  expect(within(screen.getByRole("table", { name: "Saved paper results · frozen quotes" })).getByText("$-1.00")).toBeInTheDocument();
});

it("waits for MI research before saving and retries the same comparison snapshot", async () => {
  let resolveDetail: (response: Response) => void = () => { throw new Error("Detail request was not initialized."); };
  const pendingDetail = new Promise<Response>((resolve) => { resolveDetail = resolve; });
  const bodies: Record<string, unknown>[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, options?: RequestInit) => {
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false, settings: { model_weight: 0.5 } }));
    if (url === "/api/week") return new Response(JSON.stringify({ games: [giGame(game)] }));
    if (url.endsWith("/preview")) return new Response(JSON.stringify({ ...preview,
      contests: { canonical: { game: { ...game, mapping_status: "exact" } } },
      rows: [{ ...preview.rows[0], quote: gameplanQuote }] }));
    if (url.includes("gameday/games/")) return pendingDetail;
    if (url.endsWith("/plans") && options?.method === "POST") {
      bodies.push(JSON.parse(String(options.body)));
      return bodies.length === 1
        ? new Response(JSON.stringify({ detail: "Try again." }), { status: 503 })
        : new Response(JSON.stringify(plan), { status: 201 });
    }
    return new Response(JSON.stringify({}));
  }));
  renderTools("/gameplan?team=Home%20U");
  await screen.findByRole("article", { name: "Away U at Home U" });
  await userEvent.click(screen.getByRole("checkbox", { name: "Moneyline: Away U · $1 paper" }));
  expect(screen.getByRole("button", { name: "Save paper plan for Away U at Home U" })).toBeDisabled();
  resolveDetail(new Response(JSON.stringify({ ...analysis, game: { ...game, canonical_contest_id: "canonical" } })));
  await screen.findByRole("group", { name: "Liwei: Away U 38%, Home U 60%, push 2%" });
  await userEvent.click(screen.getByRole("button", { name: "Save paper plan for Away U at Home U" }));
  await screen.findByText("Try again.");
  await userEvent.click(screen.getByRole("button", { name: "Save paper plan for Away U at Home U" }));
  await screen.findByText("Paper plan saved");
  expect(bodies).toHaveLength(2);
  expect(bodies[1]).toEqual(bodies[0]);
  expect(bodies[0]).toMatchObject({ comparison_snapshot: { mi: { prediction: { home_points: 28.5, away_points: 17.2 },
    moneyline: { kind: "outcomes", values: { home: 0.6, away: 0.38, push: 0.02 } } } } });
});

it("filters the loaded GI-matched Gameplan games by team", async () => {
  const fetcher = vi.fn(async (url: string, options?: RequestInit) => {
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false }));
    if (url === "/api/week") return new Response(JSON.stringify({ week: 13, games: [giGame(game)] }));
    if (url.includes("/preview")) {
      expect(options?.method).toBe("POST");
      return new Response(JSON.stringify({ ...preview, rows: [{ ...preview.rows[0], quote: gameplanQuote }] }));
    }
    return new Response(JSON.stringify(analysis));
  });
  vi.stubGlobal("fetch", fetcher);
  renderTools("/gameplan?team=Home%20U");
  await screen.findByRole("article", { name: "Away U at Home U" });
  await userEvent.clear(screen.getByRole("searchbox", { name: "Find a team" }));
  await userEvent.type(screen.getByRole("searchbox", { name: "Find a team" }), "Away U");
  await userEvent.click(screen.getByRole("button", { name: "Preview" }));
  await screen.findByText(/Preview expires/);
  const request = fetcher.mock.calls.find(([url]) => url.includes("/preview"));
  expect(JSON.parse(String(request?.[1]?.body))).toMatchObject({ team: null, offset: 0 });
  expect(screen.getByRole("article", { name: "Away U at Home U" })).toBeInTheDocument();
});

it.each([
  ["valid settings", { model_weight: 0.5 }, gameplanQuote, true],
  ["missing model weight", {}, gameplanQuote, false],
  ["missing spread price", { model_weight: 0.5 }, { ...gameplanQuote, away_spread_price: null }, false],
] as const)("uses the selected-book GI estimate in Gameplan with %s", async (_label, settings, quote, available) => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false, settings }));
    if (url === "/api/week") return new Response(JSON.stringify({ week: 13, games: [{
      ...giGame(game), home_colors: ["#ba0c2f", "#ffffff"], away_colors: ["#00274c", "#ffffff"],
      betting_analysis: { model_home_win_prob: 0.6, margin_sd: 15,
        spread: { home_spread: -2.5, pick: "Home U", cover_prob: 0.9 } },
    }] }));
    if (url.endsWith("/preview")) return new Response(JSON.stringify({ ...preview, rows: [{ ...preview.rows[0], quote }] }));
    return new Response(JSON.stringify(analysis));
  }));
  renderTools("/gameplan?team=Home%20U");
  const card = await screen.findByRole("article", { name: "Away U at Home U" });
  const spread = within(card).getByRole("group", { name: "Spread probabilities" });
  const gi = within(spread).queryByRole("group", { name: /Mike: Home U covers/ });
  if (available) {
    expect(gi).toHaveAccessibleName("Mike: Home U covers 57%, not cover 43% (continuous approximation; pushes not modeled)");
    expect(gi?.querySelectorAll("rect")[0]).toHaveAttribute("fill", "#00274c");
    expect(gi?.querySelectorAll("rect")[1]).toHaveAttribute("fill", "#ba0c2f");
  } else {
    expect(gi).not.toBeInTheDocument();
  }
  expect(screen.getByRole("region", { name: "Gameplan comparison notes" })).toHaveTextContent("does not model pushes");
  expect(screen.getByRole("region", { name: "Gameplan comparison notes" })).not.toHaveTextContent("Mike - Game Intelligence");
});

it("saves only the clicked contest and retains selections across bookmakers", async () => {
  const secondGame = { ...game, game_id: "game-2", away_team: "Second U" };
  const row = preview.rows[0];
  const data: Preview = { ...preview,
    contests: { canonical: { game }, second: { game: secondGame } },
    rows: [
      { ...row, quote: gameplanQuote },
      { ...row, key: "book-two", quote: { ...gameplanQuote, bookmaker_key: "book-two" } },
      { ...row, key: "second-row", canonical_contest_id: "second", quote: gameplanQuote },
    ],
  };
  const calls: Record<string, unknown>[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, options?: RequestInit) => {
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false }));
    if (url === "/api/week") return new Response(JSON.stringify({ games: [giGame(game), giGame(secondGame)] }));
    if (url.endsWith("/preview")) return new Response(JSON.stringify(data));
    if (url.endsWith("/plans")) {
      calls.push(JSON.parse(String(options?.body)));
      return new Response(JSON.stringify(plan), { status: 201 });
    }
    return new Response(JSON.stringify(analysis));
  }));
  renderTools("/gameplan?team=Home%20U");
  const first = await screen.findByRole("article", { name: "Away U at Home U" });
  const second = screen.getByRole("article", { name: "Second U at Home U" });
  await userEvent.click(within(first).getByRole("checkbox", { name: "Moneyline: Away U · $1 paper" }));
  await userEvent.selectOptions(within(first).getByLabelText("Bookmaker"), "book-two");
  await userEvent.click(within(first).getByRole("checkbox", { name: "Moneyline: Home U · $1 paper" }));
  await userEvent.click(within(second).getByRole("checkbox", { name: "Moneyline: Second U · $1 paper" }));
  expect(within(first).getByText("2 selected · $2.00 paper exposure (all bookmakers)")).toBeInTheDocument();
  await userEvent.click(within(first).getByRole("button", { name: "Save paper plan for Away U at Home U" }));
  await screen.findByText("Paper plan saved");
  expect(calls[0]).toMatchObject({ selections: [
    { row_key: "book-two", side: "home" }, { row_key: "row-one", side: "away" },
  ] });
  expect(within(second).getByRole("checkbox", { name: "Moneyline: Second U · $1 paper" })).toBeChecked();
  expect(within(first).getByRole("button", { name: "Save paper plan for Away U at Home U" })).toBeDisabled();
});

it("loads every weekly page, excludes unavailable GI games and saves with the owning preview", async () => {
  const second = { ...game, game_id: "game-2", away_team: "Second U" };
  const missing = { ...game, game_id: "game-3", away_team: "Missing U" };
  const tied = { ...game, game_id: "game-4", away_team: "Tied U" };
  const row = { ...preview.rows[0], quote: gameplanQuote };
  const first: Preview = { ...preview, preview_id: "page-one",
    contests: { canonical: { game }, missing: { game: missing } },
    rows: [row, { ...row, key: "missing", canonical_contest_id: "missing" }],
    pagination: { total_contests: 4, next_offset: 25 } };
  const secondPage: Preview = { ...preview, preview_id: "page-two",
    contests: { second: { game: second }, tied: { game: tied } },
    rows: [{ ...row, key: "second-row", canonical_contest_id: "second" },
      { ...row, key: "tied-row", canonical_contest_id: "tied" }],
    pagination: { total_contests: 4, next_offset: null } };
  const calls: { url: string; body: Record<string, unknown> }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, options?: RequestInit) => {
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false }));
    if (url === "/api/week") return new Response(JSON.stringify({ games: [giGame(game), giGame(second),
      { ...giGame(tied), predicted_score: { "Home U": 27, "Tied U": 27 } }] }));
    if (options?.method === "POST") {
      const body = JSON.parse(String(options.body));
      calls.push({ url, body });
      if (url.endsWith("/preview")) return new Response(JSON.stringify(body.offset === 0 ? first : secondPage));
      return new Response(JSON.stringify(plan), { status: 201 });
    }
    return new Response(JSON.stringify({ ...analysis, game: { ...game, canonical_contest_id: "not-matched" } }));
  }));
  renderTools("/gameplan?team=Home%20U");
  expect(await screen.findByRole("article", { name: "Away U at Home U" })).toBeInTheDocument();
  const card = screen.getByRole("article", { name: "Second U at Home U" });
  expect(screen.queryByRole("article", { name: "Missing U at Home U" })).not.toBeInTheDocument();
  expect(screen.queryByRole("article", { name: "Tied U at Home U" })).not.toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "My saved plans and results" })).not.toBeInTheDocument();
  expect(calls.filter((call) => call.url.endsWith("/preview")).map((call) => call.body.offset)).toEqual([0, 25]);
  await userEvent.click(within(card).getByRole("checkbox", { name: "Moneyline: Second U · $1 paper" }));
  await userEvent.click(within(card).getByRole("button", { name: "Save paper plan for Second U at Home U" }));
  await screen.findByText("Paper plan saved");
  expect(calls.find((call) => call.url.endsWith("/plans"))?.body).toMatchObject({
    preview_id: "page-two", selections: [{ row_key: "second-row", side: "away" }],
  });
});

it("reports preview pagination errors after subscriber GameIntel access", async () => {
  const requests: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    requests.push(url);
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: true }));
    if (url === "/api/week") {
      return new Response(JSON.stringify({ games: [giGame(game)] }));
    }
    return new Response(JSON.stringify({ ...preview, pagination: { total_contests: 4, next_offset: 0 } }));
  }));
  renderTools("/gameplan?team=Home%20U");
  expect(await screen.findByRole("alert")).toHaveTextContent("Preview pagination did not advance");
  expect(requests.some((url) => url.endsWith("/preview"))).toBe(true);
  expect(screen.queryByRole("article")).not.toBeInTheDocument();
});

it("keeps ambiguous cross-page GI matches hidden", async () => {
  const ambiguous = { ...game, game_id: "ambiguous", away_team: "Away U Eagles" };
  const row = { ...preview.rows[0], quote: gameplanQuote };
  vi.stubGlobal("fetch", vi.fn(async (url: string, options?: RequestInit) => {
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false }));
    if (url === "/api/week") return new Response(JSON.stringify({ games: [giGame(game)] }));
    if (url.endsWith("/preview")) {
      const offset = JSON.parse(String(options?.body)).offset;
      return new Response(JSON.stringify(offset === 0
        ? { ...preview, rows: [row], pagination: { total_contests: 2, next_offset: 25 } }
        : { ...preview, preview_id: "page-two", contests: { other: { game: ambiguous } },
          rows: [{ ...row, key: "other", canonical_contest_id: "other" }], pagination: { total_contests: 2, next_offset: null } }));
    }
    return new Response(JSON.stringify(analysis));
  }));
  renderTools("/gameplan?team=Home%20U");
  expect(await screen.findByText("No Mike-eligible games match this selection.")).toBeInTheDocument();
  expect(screen.queryByRole("article")).not.toBeInTheDocument();
});

it("handles an empty personal history without showing another owner's plans", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ items: [], total: 0 }))));
  renderTools("/gamehut");
  expect(await screen.findByText("No saved paper plans")).toBeInTheDocument();
  const notes = screen.getByRole("region", { name: "Gamehut notes" });
  expect(within(notes).getByText("Disclaimer").closest("details")).not.toHaveAttribute("open");
  expect(within(notes).getByText(/Your saved paper plans only/)).not.toBeVisible();
  await userEvent.click(within(notes).getByText("Disclaimer"));
  expect(within(notes).getByText(/Your saved paper plans only/)).toBeVisible();
  expect(notes).not.toHaveTextContent("Mike - Game Intelligence");
  expect(notes).toHaveTextContent("Your saved paper plans only.");
  expect(notes).toHaveTextContent("Pending and unresolved results are not counted as profit.");
  expect(notes).toHaveTextContent("Raima shows the outright winner for moneyline and the actual covering side for the selected spread");
  expect(notes).toHaveTextContent("Pavlos indicates the bookmaker's favorite, not a predicted cover.");
  expect(screen.getByRole("searchbox", { name: "Find a team" }).compareDocumentPosition(notes)
    & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
});

it("shows compact results inside saved plans and searches all plan pages by team", async () => {
  const second = { ...plan, plan_id: "plan-two", name: "Another plan" };
  const fetcher = vi.fn(async (url: string) => {
    if (url.startsWith("/api/subscriber/gameplan/plans?")) {
      const params = new URL(url, "http://localhost").searchParams;
      if (params.get("team") === "other") return new Response(JSON.stringify({ items: [], total: 0 }));
      if (params.get("team")) return new Response(JSON.stringify({ items: [second], total: 1 }));
      return new Response(JSON.stringify({ items: [plan, second], total: 11 }));
    }
    if (url.includes("/plan-one/results")) return new Response(JSON.stringify(plan));
    if (url.includes("/plan-two/results")) return new Response(JSON.stringify(second));
    return new Response(JSON.stringify(analysis));
  });
  vi.stubGlobal("fetch", fetcher);
  renderTools("/gamehut");
  expect(await screen.findByText("My experiment")).toBeInTheDocument();
  await waitFor(() => expect(screen.getAllByRole("button", { name: "Expand Away U at Home U" })).toHaveLength(2));
  expect(screen.queryByRole("link", { name: "View results" })).not.toBeInTheDocument();
  const controls = screen.getAllByRole("button", { name: "Expand Away U at Home U" });
  expect(controls[0].getAttribute("aria-controls")).not.toBe(controls[1].getAttribute("aria-controls"));
  await userEvent.click(controls[0]);
  expect(screen.getAllByRole("table", { name: "Saved paper results · frozen quotes" })).toHaveLength(1);
  expect(screen.getByRole("button", { name: "Next plans" })).toBeEnabled();
  const search = screen.getByRole("searchbox", { name: "Find a team" });
  await userEvent.type(search, "home");
  await waitFor(() => expect(fetcher.mock.calls.some(([url]) => url.includes("team=home"))).toBe(true));
  expect(await screen.findByText("1 matching plans")).toBeInTheDocument();
  expect(screen.queryByText("My experiment")).not.toBeInTheDocument();
  expect(await screen.findByRole("button", { name: "Expand Away U at Home U" })).toBeInTheDocument();
  await userEvent.clear(search);
  await userEvent.type(search, "other");
  expect(await screen.findByText("No saved plans match this team.")).toBeInTheDocument();
});

it.each(["/gamehut", "/gamehut?plan=plan-one"])("loads team colors once for Gamehut cards at %s and retries errors", async (path) => {
  let colorRequests = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.startsWith("/api/team-colors")) {
      colorRequests++;
      return colorRequests === 1 ? new Response(JSON.stringify({ detail: "Color service offline" }), { status: 503 })
        : new Response(JSON.stringify({ teams: { "Away U": ["#00274c", "#ffcb05"], "Home U": ["#ba0c2f", "#ffffff"] } }));
    }
    if (url.includes("/plan-one/results")) return new Response(JSON.stringify(plan));
    if (url.includes("/gameplan/plans?")) return new Response(JSON.stringify({ items: [plan], total: 1 }));
    return new Response(JSON.stringify(analysis));
  }));
  renderTools(path);
  const card = await screen.findByRole("article", { name: "Away U at Home U" });
  const heading = within(card).getByRole("heading", { name: "Away U at Home U" });
  expect(heading.querySelector("svg g > path:first-child")).toHaveAttribute("fill", "#D9CDB9");
  await userEvent.click(await screen.findByRole("button", { name: "Retry team colors" }));
  await waitFor(() => expect(heading.querySelector("svg g > path:first-child")).toHaveAttribute("fill", "#00274c"));
  expect(heading.querySelector("svg g > path:nth-child(2)")).toHaveAttribute("stroke", "#ffcb05");
  expect(colorRequests).toBe(2);
  expect(screen.queryByText(/Team colors unavailable/)).not.toBeInTheDocument();
});

it("shows individual plan loading failures without hiding other plans", async () => {
  const second = { ...plan, plan_id: "plan-two", name: "Another plan" };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.includes("?limit=")) return new Response(JSON.stringify({ items: [plan, second], total: 2 }));
    if (url.includes("/plan-one/results")) return new Response(JSON.stringify({ detail: "Results unavailable" }), { status: 503 });
    if (url.includes("/plan-two/results")) return new Response(JSON.stringify(second));
    return new Response(JSON.stringify(analysis));
  }));
  renderTools("/gamehut");
  expect(await screen.findByRole("alert")).toHaveTextContent("Results unavailable");
  expect(await screen.findByRole("button", { name: "Expand Away U at Home U" })).toBeInTheDocument();
});

it("surfaces server errors and clears access after revocation", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url === "/api/status"
    ? new Response(JSON.stringify({ access_code_required: true }))
    : new Response(JSON.stringify({ detail: "Not approved" }), { status: 403 })));
  renderTools("/gameday");
  expect(await screen.findByRole("alert")).toHaveTextContent("no longer approved");
  await waitFor(() => expect(context.signOut).toHaveBeenCalled());
});

it("loads Gameintel with the subscriber session without a separate access code", async () => {
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: true }));
    if (url === "/api/week") {
      expect(new Headers(init?.headers).get("Authorization")).toBe("Bearer user-token");
      return new Response(JSON.stringify({ week: 13, games: [giGame(game)] }));
    }
    return new Response(JSON.stringify(url.includes("?") ? { items: [game] } : analysis));
  });
  vi.stubGlobal("fetch", fetcher);
  renderTools("/gameday");
  const card = await screen.findByRole("article", { name: "Away U at Home U" });
  await userEvent.click(within(card).getByRole("button", { name: "Expand Away U at Home U" }));
  const moneyline = within(card).getByRole("region", { name: "Moneyline comparison" });
  expect(await within(moneyline).findByText("17.2 / 28.5")).toBeInTheDocument();
  expect(within(moneyline).getByRole("img")).toHaveAccessibleDescription(/Liwei pick: Home U/);
  await waitFor(() => expect(within(card).getByRole("img", { name: /Moneyline: / })).toHaveAccessibleDescription(/Mike pick: Home U/));
  expect(screen.queryByLabelText("Access code")).not.toBeInTheDocument();
});

it("shows per-card analysis failures and retries without hiding other cards", async () => {
  let attempts = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: true }));
    if (url === "/api/week") return new Response(JSON.stringify({ week: 13, games: [] }));
    if (url.includes("gameday/games?")) return new Response(JSON.stringify({ items: [game] }));
    attempts++;
    return attempts === 1
      ? new Response(JSON.stringify({ detail: "Analysis temporarily unavailable." }), { status: 503 })
      : new Response(JSON.stringify(analysis));
  }));
  renderTools("/gameday");
  const card = await screen.findByRole("article", { name: "Away U at Home U" });
  expect(await within(card).findByRole("alert")).toHaveTextContent("Analysis temporarily unavailable.");
  expect(within(card).getByRole("button", { name: "Expand Away U at Home U" })).toHaveAttribute("aria-expanded", "false");
  expect(within(card).queryByText("Two or more picks undecided in a comparison.")).not.toBeInTheDocument();
  expect(within(card).getByRole("img", { name: "Moneyline: 0 agreement edges" })).toHaveAccessibleDescription(/Liwei: Analysis failed/);
  await userEvent.click(within(card).getByRole("button", { name: "Expand Away U at Home U" }));
  const moneyline = within(card).getByRole("region", { name: "Moneyline comparison" });
  expect(within(moneyline).getAllByText("Analysis failed")).toHaveLength(2);
  await userEvent.click(within(card).getByRole("button", { name: "Try again" }));
  expect(await within(moneyline).findByText("17.2 / 28.5")).toBeInTheDocument();
});

it("limits in-flight analysis requests across pages and cancels them when changing tabs", async () => {
  const games = Array.from({ length: 11 }, (_, i) => ({
    ...game, game_id: `game-${i}`, away_team: `Away ${i}`, home_team: `Home ${i}`,
  }));
  let active = 0;
  let maximum = 0;
  let aborted = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: true }));
    if (url === "/api/week") return new Response(JSON.stringify({ week: 13, games: [] }));
    if (url.includes("gameday/games?")) return new Response(JSON.stringify({ items: games }));
    active++;
    maximum = Math.max(maximum, active);
    return new Promise<Response>((resolve, reject) => {
      init?.signal?.addEventListener("abort", () => {
        active--;
        aborted++;
        reject(new DOMException("Aborted", "AbortError"));
      }, { once: true });
      if (url.endsWith("game-10")) {
        active--;
        resolve(new Response(JSON.stringify({ ...analysis, game: games[10] })));
      }
    });
  }));
  renderTools("/gameday");
  await waitFor(() => expect(active).toBe(2));
  expect(screen.getByRole("status")).toHaveTextContent("Checking games as analysis loads");
  expect(maximum).toBe(2);
  expect(screen.getByText("Games 1–10 of 11")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Next games" }));
  expect(await screen.findByText("Games 11–11 of 11")).toBeInTheDocument();
  expect(aborted).toBe(0);
  expect(screen.getByRole("article", { name: "Away 10 at Home 10" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Started" }));
  await waitFor(() => expect(aborted).toBe(2));
});

it("hides undecided games before pagination while retaining other cards", async () => {
  const games = Array.from({ length: 12 }, (_, i) => ({
    ...game, game_id: `order-${i}`, away_team: `Team ${String(i).padStart(2, "0")}`, home_team: `Home ${String(i).padStart(2, "0")}`,
  }));
  const intelGames = games.map((item, i) => ({
    home_team: item.home_team, away_team: item.away_team, start_date: item.commence_time,
    predicted_score: i === 0 ? { [item.home_team]: 27 } : { [item.home_team]: 27, [item.away_team]: 19 },
  }));
  const noSpread = { ...analysis.quotes[1], home_spread: null, away_spread: null };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false }));
    if (url === "/api/week") return new Response(JSON.stringify({ week: 13, games: intelGames }));
    if (url.includes("gameday/games?")) return new Response(JSON.stringify({ items: games }));
    if (url.includes("odds-history")) return new Response(JSON.stringify({
      items: [], as_of: analysis.as_of, next_offset: null, truncated: false,
    }));
    const index = Number(url.split("/").pop()?.replace("order-", ""));
    const result = index === 0
      ? { ...analysis, forecast: { status: "unavailable", prediction: null } }
      : index === 1 ? { ...analysis, quotes: [analysis.quotes[0], noSpread] } : analysis;
    return new Response(JSON.stringify(result));
  }));
  renderTools("/gameday");
  await waitFor(() => expect(screen.getByText("Games 1–10 of 10")).toBeInTheDocument());
  expect(screen.queryByRole("article", { name: "Team 00 at Home 00" })).not.toBeInTheDocument();
  expect(screen.queryByRole("article", { name: "Team 01 at Home 01" })).not.toBeInTheDocument();
  const regular = screen.getByRole("article", { name: "Team 02 at Home 02" });
  expect(within(regular).getByRole("button", { name: "Expand Team 02 at Home 02" })).toHaveAttribute("aria-expanded", "false");
  await userEvent.click(within(regular).getByRole("button", { name: "Expand Team 02 at Home 02" }));
  expect(within(regular).getByRole("group", { name: "Odds comparisons" })).toBeVisible();
  await userEvent.click(within(regular).getByRole("button", { name: "Collapse Team 02 at Home 02" }));
  expect(within(regular).getByRole("group", { name: "Compact odds comparisons" })).toBeVisible();
  expect(screen.getByRole("button", { name: "Next games" })).toBeDisabled();
  expect(screen.getByRole("heading", { name: new Date(game.commence_time).toLocaleDateString(undefined, { weekday: "long", year: "numeric", month: "long", day: "numeric" }) })).toBeInTheDocument();
  expect(screen.getByRole("region", { name: "Gametime notes" })).toHaveTextContent("2 games are hidden because at least two picks are undecided");
});

it("recomputes visibility and clamps pagination after selecting a bookmaker with undecided spreads", async () => {
  const games = Array.from({ length: 11 }, (_, i) => ({
    ...game, game_id: `book-${i}`, away_team: `Away ${i}`, home_team: `Home ${i}`,
  }));
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false }));
    if (url === "/api/week") return new Response(JSON.stringify({ week: 13, games: games.map(giGame) }));
    if (url.includes("gameday/games?")) return new Response(JSON.stringify({ items: games }));
    return new Response(JSON.stringify({ ...analysis, quotes: [
      { ...analysis.quotes[0], home_spread: null, away_spread: null }, analysis.quotes[1],
    ] }));
  }));
  renderTools("/gameday");
  await waitFor(() => expect(screen.getByText("Games 1–10 of 11")).toBeInTheDocument());
  await userEvent.click(screen.getByRole("button", { name: "Next games" }));
  const card = await screen.findByRole("article", { name: "Away 10 at Home 10" });
  await userEvent.click(within(card).getByRole("button", { name: "Expand Away 10 at Home 10" }));
  await userEvent.selectOptions(within(card).getByLabelText("Bookmakers"), "old");
  expect(screen.queryByRole("article", { name: "Away 10 at Home 10" })).not.toBeInTheDocument();
  expect(screen.getByText("Games 1–10 of 10")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Next games" })).toBeDisabled();
});

it("classifies both statuses after GI loading and toggles animation across compact and expanded views", async () => {
  const items = ["Ready", "No Match", "Tied", "Push", "Started"].map((name) => ({
    ...game, game_id: name, away_team: name, home_team: name === "Ready" ? "Home U" : `${name} Home`,
    game_status: name === "Started" || name === "No Match" ? "started" : "scheduled",
  }));
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false }));
    if (url === "/api/week") return new Response(JSON.stringify({ week: 13, games: items.filter((item) => item.game_id !== "No Match").map((item) => ({
      home_team: item.home_team, away_team: item.away_team, start_date: item.commence_time,
      predicted_score: { [item.home_team]: 27, [item.away_team]: item.game_id === "Tied" ? 27 : item.game_id === "Push" ? 24 : 19 },
      betting_analysis: { model_home_win_prob: 0.6 },
    })) }));
    if (url.includes("gameday/games?")) return new Response(JSON.stringify({ items }));
    return new Response(JSON.stringify(analysis));
  }));
  renderTools("/gameday");
  const card = await screen.findByRole("article", { name: "Ready at Home U" });
  await waitFor(() => expect(within(card).getByRole("img", { name: "Moneyline: 3 agreement edges" })).toBeInTheDocument());
  const animation = screen.getByRole("checkbox", { name: "Animate agreement" });
  expect(animation).toBeChecked();
  expect(within(card).getByRole("img", { name: "Moneyline: 3 agreement edges" }).querySelectorAll(".agreement-edge-animated")).toHaveLength(3);
  expect(within(card).getByRole("img", { name: "Moneyline: 3 agreement edges" })).toHaveAccessibleDescription(/Mike: Home U, Ready 40%, Home U 60%/);
  await userEvent.click(animation);
  expect(within(card).getByRole("img", { name: "Moneyline: 3 agreement edges" }).querySelectorAll(".agreement-edge-animated")).toHaveLength(0);
  await userEvent.click(within(card).getByRole("button", { name: "Expand Ready at Home U" }));
  const expanded = within(card).getByRole("img", { name: "Moneyline: 3 agreement edges" });
  expect(expanded.querySelectorAll(".agreement-edge-animated")).toHaveLength(0);
  await userEvent.click(animation);
  expect(expanded.querySelectorAll(".agreement-edge-animated")).toHaveLength(3);
  expect(screen.getByRole("article", { name: "Tied at Tied Home" })).toBeInTheDocument();
  expect(screen.getByRole("article", { name: "Push at Push Home" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Started" }));
  expect(screen.getByRole("article", { name: "Started at Started Home" })).toBeInTheDocument();
  expect(screen.getByRole("article", { name: "No Match at No Match Home" })).toBeInTheDocument();
});

it("searches all fetched teams, resets pagination, and displays the reported kickoff for started games", async () => {
  const games = Array.from({ length: 12 }, (_, i) => ({
    ...game, game_id: `search-${i}`, away_team: `Away ${i}`, home_team: i === 10 ? "Home U" : `Home ${i}`,
    ...(i === 10 ? {
      display_commence_time: "2026-12-01T20:30:00Z",
      commence_time: "2026-12-01T16:00:00Z",
      schedule_observed_at: "2026-12-01T15:00:00Z",
      schedule_conflict: true, game_status: "started",
    } : {}),
  }));
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: true }));
    if (url.includes("gameday/games?")) return new Response(JSON.stringify({ items: games }));
    if (url.includes("odds-history")) return new Response(JSON.stringify({
      items: [], as_of: "2026-12-01T21:00:00Z", next_offset: null, truncated: false,
    }));
    return new Response(JSON.stringify({ ...analysis, as_of: "2026-12-01T21:00:00Z" }));
  }));
  renderTools("/gameday");
  await screen.findByText("Games 1–10 of 11");
  expect(screen.getByRole("button", { name: "Upcoming" })).toHaveAttribute("aria-pressed", "true");
  expect(screen.queryByRole("article", { name: "Away 10 at Home U" })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Next games" }));
  await screen.findByText("Games 11–11 of 11");
  expect(screen.getByRole("article", { name: "Away 11 at Home 11" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Started" }));
  expect(screen.getByRole("button", { name: "Started" })).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByText("Games 1–1 of 1")).toBeInTheDocument();
  await userEvent.type(screen.getByLabelText("Search teams"), "aWaY 10");
  expect(screen.getByText("Games 1–1 of 1")).toBeInTheDocument();
  const card = screen.getByRole("article", { name: "Away 10 at Home U" });
  expect(within(card).getByText(/Started \(final status unknown\)/)).toBeInTheDocument();
  expect(within(card).getByText(/Kickoff:/)).toHaveTextContent(new Date("2026-12-01T20:30:00Z").toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit", timeZoneName: "short" }));
  expect(within(card).queryByText(/Conflicting kickoff times/)).not.toBeInTheDocument();
  expect(within(card).queryByText(/Schedule source last observed/)).not.toBeInTheDocument();
  await userEvent.click(within(card).getByRole("button", { name: "Expand Away 10 at Home U" }));
  expect(await within(within(card).getByRole("region", { name: "Moneyline comparison" })).findByText("17.2 / 28.5")).toBeInTheDocument();
  expect(within(card).queryByText(/Liwei: current analysis/)).not.toBeInTheDocument();
  expect(within(card).queryByText(/Current analysis after the conservative pregame cutoff/)).not.toBeInTheDocument();
  await userEvent.click(within(card).getByRole("button", { name: "View analysis" }));
  expect(within(card).queryByText(/This analysis was computed after the conservative pregame cutoff/)).not.toBeInTheDocument();
  const notes = screen.getByRole("region", { name: "Gametime notes" });
  expect(within(notes).getByText(/This analysis was computed after the conservative pregame cutoff/)).not.toBeVisible();
  await userEvent.click(within(notes).getByText("Disclaimer"));
  expect(within(notes).getByText(/This analysis was computed after the conservative pregame cutoff/)).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Upcoming" }));
  expect(screen.getByDisplayValue("aWaY 10")).toBeInTheDocument();
  expect(screen.getByText("No teams match your search in this tab.")).toBeInTheDocument();
  await userEvent.clear(screen.getByLabelText("Search teams"));
  expect(screen.getByText("Games 1–10 of 11")).toBeInTheDocument();
});

it("groups remaining games by reported local kickoff date", async () => {
  const firstDay = new Date(2026, 11, 1, 14).toISOString();
  const lateFirstDay = new Date(2026, 11, 1, 18).toISOString();
  const secondDay = new Date(2026, 11, 2, 14).toISOString();
  const items: UpcomingGame[] = [
    { ...game, game_id: "group-second", away_team: "Second Day", home_team: "Second Home", commence_time: secondDay },
    { ...game, game_id: "group-undecided", away_team: "Undecided", home_team: "Undecided Home", commence_time: firstDay },
    { ...game, game_id: "group-ready", away_team: "Ready", home_team: "Ready Home", commence_time: secondDay, display_commence_time: lateFirstDay },
  ];
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false }));
    if (url === "/api/week") return new Response(JSON.stringify({ week: 13, games: items.map((item) => ({
      home_team: item.home_team, away_team: item.away_team, start_date: item.display_commence_time ?? item.commence_time,
      predicted_score: { [item.home_team]: 27, [item.away_team]: 19 },
    })) }));
    if (url.includes("gameday/games?")) return new Response(JSON.stringify({ items }));
    return new Response(JSON.stringify(url.endsWith("group-undecided")
      ? { ...analysis, forecast: { status: "unavailable", prediction: null },
        quotes: [{ ...analysis.quotes[1], home_h2h_price: -110, away_h2h_price: -110 }] } : analysis));
  }));
  renderTools("/gameday");
  const firstHeading = new Date(firstDay).toLocaleDateString(undefined, { weekday: "long", year: "numeric", month: "long", day: "numeric" });
  const secondHeading = new Date(secondDay).toLocaleDateString(undefined, { weekday: "long", year: "numeric", month: "long", day: "numeric" });
  await waitFor(() => expect(screen.getAllByRole("article").map((card) => card.getAttribute("aria-label")))
    .toEqual(["Ready at Ready Home", "Second Day at Second Home"]));
  const firstSection = screen.getByRole("heading", { name: firstHeading }).parentElement!;
  const secondSection = screen.getByRole("heading", { name: secondHeading }).parentElement!;
  expect(within(firstSection).getAllByRole("article")).toHaveLength(1);
  expect(within(secondSection).getAllByRole("article")).toHaveLength(1);
  const card = within(firstSection).getByRole("article", { name: "Ready at Ready Home" });
  expect(within(card).getByText(/Kickoff:/)).toHaveTextContent(new Date(lateFirstDay).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit", timeZoneName: "short" }));
  expect(within(card).getByText(/Kickoff:/)).not.toHaveTextContent(firstHeading);
});

it("cancels outstanding card requests when switching status tabs", async () => {
  const games = [
    { ...game, game_id: "scheduled", game_status: "scheduled" },
    { ...game, game_id: "started", game_status: "started", away_team: "Started U" },
  ];
  let aborted = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (url.startsWith("/api/week-windows")) return new Response(JSON.stringify({ windows: [] }));
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: true }));
    if (url === "/api/week") return new Response(JSON.stringify({ week: 13, games: [] }));
    if (url.includes("gameday/games?")) return new Response(JSON.stringify({ items: games }));
    if (url.endsWith("/started")) return new Response(JSON.stringify(analysis));
    return new Promise<Response>((_resolve, reject) => {
      init?.signal?.addEventListener("abort", () => {
        aborted++;
        reject(new DOMException("Aborted", "AbortError"));
      }, { once: true });
    });
  }));
  renderTools("/gameday");
  await screen.findByRole("article", { name: "Away U at Home U" });
  await waitFor(() => expect(within(screen.getByRole("region", { name: "Moneyline compact comparison" }))
    .getByRole("img")).toHaveAccessibleDescription(/Liwei: Loading/));
  await userEvent.click(screen.getByRole("button", { name: "Started" }));
  await waitFor(() => expect(aborted).toBe(1));
  expect(screen.queryByRole("article", { name: "Away U at Home U" })).not.toBeInTheDocument();
  expect(screen.getByRole("article", { name: "Started U at Home U" })).toBeInTheDocument();
});
