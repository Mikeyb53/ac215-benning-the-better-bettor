import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { Gamehut, Gameplan, Gametime } from "./SubscriberTools";
import { SessionContext, type SessionContextValue } from "../useSubscriberSession";
import type { Plan, Preview, UpcomingGame } from "../subscriberApi";

const session = {
  subscriber_id: "subscriber-one", credential: "user-token",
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
  return render(<SessionContext.Provider value={value}><MemoryRouter initialEntries={[path]}>
    <Routes>
      <Route path="/gameday" element={<Gametime />} />
      <Route path="/gameplan" element={<Gameplan />} />
      <Route path="/gamehut" element={<Gamehut />} />
    </Routes>
  </MemoryRouter></SessionContext.Provider>);
}
afterEach(() => { vi.unstubAllGlobals(); vi.clearAllMocks(); sessionStorage.clear(); });

it("requires subscriber login without fetching staff APIs", () => {
  const fetcher = vi.fn();
  vi.stubGlobal("fetch", fetcher);
  renderTools("/gameday", { ...context, session: null });
  expect(screen.getByText("Log in to use Gametime")).toBeInTheDocument();
  expect(screen.getByText("Against all Odds")).toBeInTheDocument();
  expect(fetcher).not.toHaveBeenCalled();
});

it.each([
  ["/gameplan", "Lock and Loaded"],
  ["/gamehut", "Game Rewind"],
])("shows the requested subtitle for %s", (path, subtitle) => {
  renderTools(path, { ...context, session: null });
  expect(screen.getByText(subtitle)).toBeInTheDocument();
  expect(screen.queryByText(/Paper scenarios only\. No wagers are placed/)).not.toBeInTheDocument();
});

it("loads subscriber Gameday and links a contest into Gameplan", async () => {
  const currentAnalysis = { ...analysis, quotes: [
    { ...analysis.quotes[0], home_spread_price: -110, away_spread_price: 100 },
    analysis.quotes[1],
  ] };
  const fetcher = vi.fn(async (url: string, options?: RequestInit) => {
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
  expect(within(actions).getByRole("link", { name: "Create paper plan" })).toHaveAttribute("href", "/gameplan?team=Home%20U");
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
  expect(notes).toHaveTextContent("Mike - Game Intelligence · Liwei - Market Intelligence · Pavlos - Bookmaker · Reima - Game Result");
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
  expect(within(card).getByRole("region", { name: "Game analysis" })).toHaveTextContent("Educational analysis only.");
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
  expect(screen.getByRole("link", { name: "Create paper plan" })).toHaveAttribute("href", "/gameplan?team=Home%20U");
  const [url, options] = fetcher.mock.calls.find(([url]) => url.includes("gameday/games?"))!;
  expect(url).toBe("/api/subscriber/gameday/games?limit=100");
  expect(new Headers(options?.headers).get("Authorization")).toBe("Bearer user-token");
});

it("shows model spreads in away/home order and handles tied and missing scores", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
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

it("does not compute a model spread or total from a missing score", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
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
  await userEvent.click(await screen.findByRole("button", { name: "TRUEUP" }));
  const card = await screen.findByRole("article", { name: "Away U at Home U" });
  expect(await within(card).findByText("Two or more picks undecided in a comparison.")).toBeInTheDocument();
  await userEvent.click(await within(card).findByRole("button", { name: "Expand Away U at Home U" }));
  const spread = within(card).getByRole("region", { name: "Spread comparison" });
  await waitFor(() => expect(within(spread).getAllByText("Total: —")).toHaveLength(2));
  expect(within(spread).getAllByText("— / —")).toHaveLength(2);
  expect(within(spread).getByText("+3 (+105) /")).toBeInTheDocument();
});

it("shows the matched Gameintel names when market names include mascots", async () => {
  const marketGame = { ...game, away_team: "Away U Eagles", home_team: "Home U Wildcats" };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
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
  expect(within(card).getByText("Unverified Gameintel name match: Away U at Home U")).toBeInTheDocument();
});

it("keeps MI contest names and neutral helmets without a unique Gameintel match", async () => {
  const marketGame = { ...game, away_team: "Away U Eagles", home_team: "Home U Wildcats" };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false }));
    if (url === "/api/week") return new Response(JSON.stringify({ week: 13, games: [] }));
    if (url.includes("odds-history")) return new Response(JSON.stringify({ items: [], as_of: analysis.as_of, next_offset: null, truncated: false }));
    return new Response(JSON.stringify(url.includes("?") ? { items: [marketGame] } : analysis));
  }));
  renderTools("/gameday");
  await userEvent.click(await screen.findByRole("button", { name: "TRUEUP" }));
  const card = await screen.findByRole("article", { name: "Away U Eagles at Home U Wildcats" });
  await userEvent.click(within(card).getByRole("button", { name: "Expand Away U Eagles at Home U Wildcats" }));
  expect(await within(card).findAllByText("No unique match")).toHaveLength(2);
  const heading = within(card).getByRole("heading", { name: "Away U Eagles at Home U Wildcats" });
  expect(Array.from(heading.querySelectorAll("svg g > path:first-child"), (path) => path.getAttribute("fill")))
    .toEqual(["#D9CDB9", "#D9CDB9"]);
  expect(within(card).getByRole("link", { name: "Create paper plan" })).toHaveAttribute("href", "/gameplan?team=Home%20U%20Wildcats");
  await userEvent.click(within(card).getByRole("button", { name: "View analysis" }));
  expect(within(card).getByText("Liwei contest: Away U Eagles at Home U Wildcats")).toBeInTheDocument();
});

it("updates picks and edges in both panels when the bookmaker changes", async () => {
  const oppositeQuote = { ...analysis.quotes[0], home_h2h_price: 150, away_h2h_price: -130, home_spread: 4, away_spread: -4 };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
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

it("previews and saves selected paper rows then shows Gamehut results", async () => {
  const calls: { url: string; body?: Record<string, unknown> }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, options?: RequestInit) => {
    const body = options?.body ? JSON.parse(String(options.body)) : undefined;
    calls.push({ url, body });
    if (url.endsWith("/preview")) return new Response(JSON.stringify({ ...preview, rows: [{ ...preview.rows[0], quote: gameplanQuote }] }));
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
  renderTools("/gameplan");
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
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false }));
    if (url === "/api/week") return new Response(JSON.stringify({ week: 13, games: [giGame(game)] }));
    if (url.includes("/preview")) {
      expect(options?.method).toBe("POST");
      return new Response(JSON.stringify({ ...preview, rows: [{ ...preview.rows[0], quote: gameplanQuote }] }));
    }
    return new Response(JSON.stringify(analysis));
  });
  vi.stubGlobal("fetch", fetcher);
  renderTools("/gameplan");
  await screen.findByRole("article", { name: "Away U at Home U" });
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
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false, settings }));
    if (url === "/api/week") return new Response(JSON.stringify({ week: 13, games: [{
      ...giGame(game), home_colors: ["#ba0c2f", "#ffffff"], away_colors: ["#00274c", "#ffffff"],
      betting_analysis: { model_home_win_prob: 0.6, margin_sd: 15,
        spread: { home_spread: -2.5, pick: "Home U", cover_prob: 0.9 } },
    }] }));
    if (url.endsWith("/preview")) return new Response(JSON.stringify({ ...preview, rows: [{ ...preview.rows[0], quote }] }));
    return new Response(JSON.stringify(analysis));
  }));
  renderTools("/gameplan");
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
  expect(screen.getByRole("region", { name: "Gameplan comparison notes" })).toHaveTextContent("Mike - Game Intelligence · Liwei - Market Intelligence · Pavlos - Bookmaker · Reima - Game Result");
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
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false }));
    if (url === "/api/week") return new Response(JSON.stringify({ games: [giGame(game), giGame(secondGame)] }));
    if (url.endsWith("/preview")) return new Response(JSON.stringify(data));
    if (url.endsWith("/plans")) {
      calls.push(JSON.parse(String(options?.body)));
      return new Response(JSON.stringify(plan), { status: 201 });
    }
    return new Response(JSON.stringify(analysis));
  }));
  renderTools("/gameplan");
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
  renderTools("/gameplan");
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

it("requires GI access before loading a preview and reports pagination errors", async () => {
  let allowed = false;
  const requests: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    requests.push(url);
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: true }));
    if (url === "/api/week") {
      if (!allowed) return new Response(JSON.stringify({ detail: "Denied" }), { status: 401 });
      return new Response(JSON.stringify({ games: [giGame(game)] }));
    }
    return new Response(JSON.stringify({ ...preview, pagination: { total_contests: 4, next_offset: 0 } }));
  }));
  renderTools("/gameplan");
  expect(await screen.findByRole("heading", { name: "Enter the access code" })).toBeInTheDocument();
  expect(requests.some((url) => url.endsWith("/preview"))).toBe(false);
  allowed = true;
  await userEvent.type(screen.getByLabelText("Access code"), "example-code");
  await userEvent.click(screen.getByRole("button", { name: "Continue" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Preview pagination did not advance");
  expect(screen.queryByRole("article")).not.toBeInTheDocument();
});

it("keeps ambiguous cross-page GI matches hidden", async () => {
  const ambiguous = { ...game, game_id: "ambiguous", away_team: "Away U Eagles" };
  const row = { ...preview.rows[0], quote: gameplanQuote };
  vi.stubGlobal("fetch", vi.fn(async (url: string, options?: RequestInit) => {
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
  renderTools("/gameplan");
  expect(await screen.findByText("No Mike-eligible upcoming games match this team.")).toBeInTheDocument();
  expect(screen.queryByRole("article")).not.toBeInTheDocument();
});

it("handles an empty personal history without showing another owner's plans", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ items: [], total: 0 }))));
  renderTools("/gamehut");
  expect(await screen.findByText("No saved paper plans")).toBeInTheDocument();
  const notes = screen.getByRole("region", { name: "Gamehut notes" });
  expect(notes).toHaveTextContent("Mike - Game Intelligence · Liwei - Market Intelligence · Pavlos - Bookmaker · Reima - Game Result");
  expect(notes).toHaveTextContent("Your saved paper plans only.");
  expect(notes).toHaveTextContent("Pending and unresolved results are not counted as profit.");
  expect(notes).toHaveTextContent("Reima shows the outright winner for moneyline and the actual covering side for the selected spread");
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

it("keeps Gameintel access-code protected while showing independent Gameday data", async () => {
  const fetcher = vi.fn(async (url: string) => {
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: true }));
    if (url === "/api/week") return new Response(JSON.stringify({ week: 13, games: [] }));
    return new Response(JSON.stringify(url.includes("?") ? { items: [game] } : analysis));
  });
  vi.stubGlobal("fetch", fetcher);
  renderTools("/gameday");
  const card = await screen.findByRole("article", { name: "Away U at Home U" });
  await userEvent.click(within(card).getByRole("button", { name: "Expand Away U at Home U" }));
  const moneyline = within(card).getByRole("region", { name: "Moneyline comparison" });
  expect(await within(moneyline).findByText("17.2 / 28.5")).toBeInTheDocument();
  expect(within(moneyline).getByText("Access code required")).toBeInTheDocument();
  expect(within(moneyline).getByRole("img")).toHaveAccessibleDescription(/Liwei pick: Home U/);
  expect(fetcher.mock.calls.some(([url]) => url === "/api/week")).toBe(false);
  await userEvent.type(screen.getByLabelText("Access code"), "example-code");
  await userEvent.click(screen.getByRole("button", { name: "Continue" }));
  await userEvent.click(screen.getByRole("button", { name: "TRUEUP" }));
  const trueupCard = await screen.findByRole("article", { name: "Away U at Home U" });
  expect(within(trueupCard).getByRole("img", { name: /Moneyline: / })).toHaveAccessibleDescription(/Mike pick: Undecided, projected scores: No unique match/);
});

it("shows per-card analysis failures and retries without hiding other cards", async () => {
  let attempts = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: true }));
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
    ...game, game_id: `game-${i}`, away_team: `Away ${i}`,
  }));
  let active = 0;
  let maximum = 0;
  let aborted = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: true }));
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
  expect(screen.getByRole("status")).toHaveTextContent("Ordering games as analysis loads");
  expect(maximum).toBe(2);
  expect(screen.getByText("Games 1–10 of 11")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Next games" }));
  expect(await screen.findByText("Games 11–11 of 11")).toBeInTheDocument();
  expect(aborted).toBe(0);
  expect(screen.getByRole("article", { name: "Away 10 at Home U" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Started" }));
  await waitFor(() => expect(aborted).toBe(2));
});

it("routes missing GI picks to TRUEUP and allows independent card expansion", async () => {
  const games = Array.from({ length: 12 }, (_, i) => ({
    ...game, game_id: `order-${i}`, away_team: `Team ${String(i).padStart(2, "0")}`,
  }));
  const intelGames = games.map((item, i) => ({
    home_team: item.home_team, away_team: item.away_team, start_date: item.commence_time,
    predicted_score: i === 0 ? { [item.home_team]: 27 } : { [item.home_team]: 27, [item.away_team]: 19 },
  }));
  const noSpread = { ...analysis.quotes[1], home_spread: null, away_spread: null };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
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
  await waitFor(() => expect(screen.getByRole("article", { name: "Team 11 at Home U" })).toBeInTheDocument());
  expect(screen.queryByRole("article", { name: "Team 00 at Home U" })).not.toBeInTheDocument();
  expect(screen.queryByRole("article", { name: "Team 01 at Home U" })).not.toBeInTheDocument();
  const regular = screen.getByRole("article", { name: "Team 02 at Home U" });
  expect(within(regular).getByRole("button", { name: "Expand Team 02 at Home U" })).toHaveAttribute("aria-expanded", "false");
  await userEvent.click(within(regular).getByRole("button", { name: "Expand Team 02 at Home U" }));
  expect(within(regular).getByRole("group", { name: "Odds comparisons" })).toBeVisible();
  await userEvent.click(within(regular).getByRole("button", { name: "Collapse Team 02 at Home U" }));
  expect(within(regular).getByRole("group", { name: "Compact odds comparisons" })).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "TRUEUP" }));
  const cards = screen.getAllByRole("article");
  expect(screen.getByRole("heading", { name: new Date(game.commence_time).toLocaleDateString(undefined, { weekday: "long", year: "numeric", month: "long", day: "numeric" }) })).toBeInTheDocument();
  expect(cards.map((card) => card.getAttribute("aria-label"))).toEqual(["Team 00 at Home U", "Team 01 at Home U"]);
  const firstCard = cards[0];
  await userEvent.click(within(firstCard).getByRole("button", { name: "View analysis" }));
  expect(within(firstCard).getByRole("button", { name: "Collapse Team 00 at Home U" })).toHaveAttribute("aria-expanded", "true");
  expect(within(firstCard).getByRole("region", { name: "Game analysis" })).toBeVisible();
  await userEvent.click(within(firstCard).getByRole("button", { name: "Collapse Team 00 at Home U" }));
  expect(within(firstCard).getByRole("button", { name: "View analysis" })).toHaveAttribute("aria-expanded", "false");
  expect(within(firstCard).queryByRole("region", { name: "Game analysis" })).not.toBeInTheDocument();
  const spreadCard = cards[1];
  const expand = within(spreadCard).getByRole("button", { name: "Expand Team 01 at Home U" });
  expect(expand).toHaveAttribute("aria-expanded", "false");
  expect(within(spreadCard).queryByRole("group", { name: "Odds comparisons" })).not.toBeInTheDocument();
  await userEvent.click(expand);
  await userEvent.selectOptions(within(spreadCard).getByLabelText("Bookmakers"), "old");
  expect(screen.queryByRole("article", { name: "Team 01 at Home U" })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Upcoming" }));
  expect(within(screen.getByRole("article", { name: "Team 01 at Home U" }))
    .getByRole("button", { name: "Collapse Team 01 at Home U" })).toHaveAttribute("aria-expanded", "true");
});

it("classifies both statuses after GI loading and toggles animation across compact and expanded views", async () => {
  const items = ["Ready", "No Match", "Tied", "Push", "Started"].map((name) => ({
    ...game, game_id: name, away_team: name, game_status: name === "Started" || name === "No Match" ? "started" : "scheduled",
  }));
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false }));
    if (url === "/api/week") return new Response(JSON.stringify({ week: 13, games: items.filter((item) => item.game_id !== "No Match").map((item) => ({
      home_team: item.home_team, away_team: item.away_team, start_date: item.commence_time,
      predicted_score: { "Home U": 27, [item.away_team]: item.game_id === "Tied" ? 27 : item.game_id === "Push" ? 24 : 19 },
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
  await userEvent.click(screen.getByRole("button", { name: "TRUEUP" }));
  await waitFor(() => expect(screen.getAllByRole("article").map((item) => item.getAttribute("aria-label")))
    .toEqual(["No Match at Home U", "Tied at Home U", "Push at Home U"]));
  await userEvent.click(screen.getByRole("button", { name: "Started" }));
  expect(screen.getByRole("article", { name: "Started at Home U" })).toBeInTheDocument();
  expect(screen.queryByRole("article", { name: "No Match at Home U" })).not.toBeInTheDocument();
});

it("searches all fetched teams, resets pagination, and displays the reported kickoff for started games", async () => {
  const games = Array.from({ length: 12 }, (_, i) => ({
    ...game, game_id: `search-${i}`, away_team: `Away ${i}`,
    ...(i === 10 ? {
      display_commence_time: "2026-12-01T20:30:00Z",
      commence_time: "2026-12-01T16:00:00Z",
      schedule_observed_at: "2026-12-01T15:00:00Z",
      schedule_conflict: true, game_status: "started",
    } : {}),
  }));
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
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
  expect(screen.getByRole("article", { name: "Away 11 at Home U" })).toBeInTheDocument();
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
  expect(within(card).getByText(/This analysis was computed after the conservative pregame cutoff/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Upcoming" }));
  expect(screen.getByDisplayValue("aWaY 10")).toBeInTheDocument();
  expect(screen.getByText("No teams match your search in this tab.")).toBeInTheDocument();
  await userEvent.clear(screen.getByLabelText("Search teams"));
  expect(screen.getByText("Games 1–10 of 11")).toBeInTheDocument();
});

it("groups by reported local kickoff date and orders undecided games within each day", async () => {
  const firstDay = new Date(2026, 11, 1, 14).toISOString();
  const lateFirstDay = new Date(2026, 11, 1, 18).toISOString();
  const secondDay = new Date(2026, 11, 2, 14).toISOString();
  const items: UpcomingGame[] = [
    { ...game, game_id: "group-second", away_team: "Second Day", commence_time: secondDay },
    { ...game, game_id: "group-undecided", away_team: "Undecided", commence_time: firstDay },
    { ...game, game_id: "group-ready", away_team: "Ready", commence_time: secondDay, display_commence_time: lateFirstDay },
  ];
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false }));
    if (url === "/api/week") return new Response(JSON.stringify({ week: 13, games: items.map((item) => ({
      home_team: item.home_team, away_team: item.away_team, start_date: item.display_commence_time ?? item.commence_time,
      predicted_score: { "Home U": 27, [item.away_team]: 19 },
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
    .toEqual(["Ready at Home U", "Undecided at Home U", "Second Day at Home U"]));
  const firstSection = screen.getByRole("heading", { name: firstHeading }).parentElement!;
  const secondSection = screen.getByRole("heading", { name: secondHeading }).parentElement!;
  expect(within(firstSection).getAllByRole("article")).toHaveLength(2);
  expect(within(secondSection).getAllByRole("article")).toHaveLength(1);
  const card = within(firstSection).getByRole("article", { name: "Ready at Home U" });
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
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: true }));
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
