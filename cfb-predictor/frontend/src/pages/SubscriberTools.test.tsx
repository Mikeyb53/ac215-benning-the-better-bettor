import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { Gamehut, Gameplan, Gametime } from "./SubscriberTools";
import { SessionContext, type SessionContextValue } from "../useSubscriberSession";
import type { Plan, Preview } from "../subscriberApi";

const session = {
  subscriber_id: "subscriber-one", credential: "user-token",
  session_expires_at: Math.floor(Date.now() / 1000) + 3600,
};
const context: SessionContextValue = { session, expired: false, start: vi.fn(), signOut: vi.fn() };
const game = { game_id: "game-1", home_team: "Home U", away_team: "Away U", commence_time: "2026-12-01T18:00:00Z" };
const analysis = {
  game, as_of: "2026-11-26T12:10:00Z",
  forecast: { status: "available", prediction: { away_points: 17.2, home_points: 28.5, home_margin: 11.3 } },
  warnings: ["Educational analysis only."],
  quotes: [
    { bookmaker_key: "old", snapshot_timestamp: "2026-11-26T12:00:00Z", home_spread: -4, away_spread: 4, home_h2h_price: -150, away_h2h_price: 130, freshness: "stale" },
    { bookmaker_key: "new", bookmaker_title: "New Book", snapshot_timestamp: "2026-11-26T12:05:00Z", home_spread: -3, away_spread: 3, home_spread_price: -115, away_spread_price: 105, home_h2h_price: -135, away_h2h_price: 115, freshness: "fresh" },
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
  const fetcher = vi.fn(async (url: string, options?: RequestInit) => {
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false, paper_mode: true }));
    if (url === "/api/week") return new Response(JSON.stringify({ week: 13, games: [{
      home_team: "Home U", away_team: "Away U", start_date: game.commence_time,
      predicted_score: { "Home U": 27, "Away U": 19 },
    }] }));
    if (url.includes("odds-history")) return new Response(JSON.stringify({
      items: analysis.quotes, as_of: "2026-11-26T12:10:00Z", next_offset: null, truncated: false,
    }));
    expect(options?.cache).toBe("no-store");
    return new Response(JSON.stringify(url.includes("?") ? { items: [game] } : analysis));
  });
  vi.stubGlobal("fetch", fetcher);
  renderTools("/gameday");
  expect(await screen.findByText("Away U at Home U")).toBeInTheDocument();
  const card = screen.getByRole("article", { name: "Away U at Home U" });
  expect(card).toHaveClass("bg-card");
  const comparisons = within(card).getByRole("group", { name: "Odds comparisons" });
  const moneyline = within(comparisons).getByRole("region", { name: "Moneyline comparison" });
  const spreadDiagram = within(comparisons).getByRole("region", { name: "Spread comparison" });
  expect(within(comparisons).getAllByRole("region")).toHaveLength(2);
  expect(moneyline.parentElement).toHaveClass("grid");
  expect(moneyline.parentElement).not.toHaveClass("sm:grid-cols-2");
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
  expect(within(card).queryByText(/New Book · fresh/)).not.toBeInTheDocument();
  await userEvent.selectOptions(within(card).getByLabelText("Bookmakers"), "old");
  expect(within(moneyline).getByText("+130 / -150")).toBeInTheDocument();
  expect(within(spreadDiagram).getByText("+4 (—) /")).toBeInTheDocument();
  expect(within(card).queryByText(/old · stale/)).not.toBeInTheDocument();
  expect(within(card).queryByRole("region", { name: "Game analysis" })).not.toBeInTheDocument();
  const toggle = within(card).getByRole("button", { name: "View analysis" });
  await userEvent.click(toggle);
  expect(within(card).getByRole("img", { name: "Moneyline: 3 agreement edges" })).toBeInTheDocument();
  expect(within(card).getByRole("img", { name: "Spread: 3 agreement edges" })).toBeInTheDocument();
  expect(within(card).getByText(/GI = Gameintel · MI = Market Intelligence/)).toBeInTheDocument();
  expect(within(card).queryByText(/GI: Home U · MI:/)).not.toBeInTheDocument();
  expect(within(card).getByRole("region", { name: "Game analysis" })).toHaveTextContent("Educational analysis only.");
  expect(within(card).getByRole("region", { name: "Game analysis" })).toHaveTextContent("old");
  expect(within(card).getByRole("region", { name: "Game analysis" })).toHaveTextContent("stale");
  expect(await within(card).findByRole("img", { name: "Moneyline implied probability over time" })).toBeInTheDocument();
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
  const card = await screen.findByRole("article", { name: "Away U at Home U" });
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
    }] }));
    if (url.includes("odds-history")) return new Response(JSON.stringify({
      items: [], as_of: analysis.as_of, next_offset: null, truncated: false,
    }));
    return new Response(JSON.stringify(url.includes("?") ? { items: [marketGame] } : analysis));
  }));
  renderTools("/gameday");
  const card = await screen.findByRole("article", { name: "Away U Eagles at Home U Wildcats" });
  expect(await within(within(card).getByRole("region", { name: "Moneyline comparison" })).findByText("19.0 / 27.0")).toBeInTheDocument();
  const diagram = await within(card).findByRole("img", { name: "Moneyline: 3 agreement edges" });
  expect(within(diagram).getAllByText("Home U")).toHaveLength(3);
  expect(diagram).toHaveAccessibleDescription(/MI pick: Home U/);
  expect(within(diagram).queryByText("Home U Wildcats")).not.toBeInTheDocument();
  expect(within(card).getByRole("img", { name: "Spread: 3 agreement edges" })).toHaveAccessibleDescription(/BM pick: Home U/);
  expect(within(card).queryByText(/Unverified Gameintel name match/)).not.toBeInTheDocument();
  await userEvent.click(within(card).getByRole("button", { name: "View analysis" }));
  expect(within(card).getByText("Unverified Gameintel name match: Away U at Home U")).toBeInTheDocument();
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
  await within(card).findByRole("img", { name: "Moneyline: 3 agreement edges" });
  await userEvent.selectOptions(within(card).getByLabelText("Bookmakers"), "old");
  expect(within(card).getByRole("img", { name: "Moneyline: 1 agreement edges" })).toHaveAccessibleDescription(/BM pick: Away U/);
  expect(within(card).getByRole("img", { name: "Spread: 1 agreement edges" })).toHaveAccessibleDescription(/BM pick: Away U/);
});

it("previews and saves selected paper rows then shows Gamehut results", async () => {
  const calls: { url: string; body?: Record<string, unknown> }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, options?: RequestInit) => {
    const body = options?.body ? JSON.parse(String(options.body)) : undefined;
    calls.push({ url, body });
    if (url.endsWith("/preview")) return new Response(JSON.stringify(preview));
    if (options?.method === "POST") return new Response(JSON.stringify(plan), { status: 201 });
    return new Response(JSON.stringify({
      ...plan, results_as_of: "2026-12-02T12:00:00Z",
      result_summary: { all: { ...totals, model_settled_rows: 1, model_net: "-1" } },
      payload: { ...preview, rows: [{ ...preview.rows[0], model_actual: "loss", model_net: "-1" }] },
    }));
  }));
  renderTools("/gameplan?team=Home%20U");
  await userEvent.click(screen.getByRole("button", { name: "Preview paper scenarios" }));
  await screen.findByText("Paper only; not statistical EV.");
  expect(screen.getByRole("button", { name: "Save my paper plan" })).toBeDisabled();
  await userEvent.click(screen.getByRole("checkbox"));
  await userEvent.type(screen.getByLabelText("Plan name"), "My experiment");
  await userEvent.click(screen.getByRole("button", { name: "Save my paper plan" }));
  await screen.findByText("Paper plan saved");
  expect(calls[0].body).toMatchObject({ team: "Home U", snapshot_mode: "latest" });
  expect(calls[1].body).toMatchObject({ preview_id: "preview-1", row_keys: ["row-one"], name: "My experiment" });
  expect(calls[1].body?.idempotency_key).toEqual(expect.any(String));
  await userEvent.click(screen.getByRole("link", { name: "View in Gamehut" }));
  expect(await screen.findByText("Result: loss · Net: $-1.00")).toBeInTheDocument();
  expect(calls[2].url).toBe("/api/subscriber/gameplan/plans/plan-one/results");
});

it("handles an empty personal history without showing another owner's plans", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ items: [], total: 0 }))));
  renderTools("/gamehut");
  expect(await screen.findByText("No saved paper plans")).toBeInTheDocument();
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
  const moneyline = within(card).getByRole("region", { name: "Moneyline comparison" });
  expect(await within(moneyline).findByText("17.2 / 28.5")).toBeInTheDocument();
  expect(within(moneyline).getByText("Access code required")).toBeInTheDocument();
  expect(within(moneyline).getByRole("img")).toHaveAccessibleDescription(/MI pick: Home U/);
  expect(fetcher.mock.calls.some(([url]) => url === "/api/week")).toBe(false);
  await userEvent.type(screen.getByLabelText("Access code"), "example-code");
  await userEvent.click(screen.getByRole("button", { name: "Continue" }));
  expect(await within(moneyline).findByText("No unique match")).toBeInTheDocument();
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
  const moneyline = within(card).getByRole("region", { name: "Moneyline comparison" });
  expect(within(moneyline).getAllByText("Analysis failed")).toHaveLength(2);
  await userEvent.click(within(card).getByRole("button", { name: "Try again" }));
  expect(await within(moneyline).findByText("17.2 / 28.5")).toBeInTheDocument();
});

it("limits in-flight card requests and cancels them when changing pages", async () => {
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
  expect(maximum).toBe(2);
  expect(screen.getByText("Games 1–10 of 11")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Next games" }));
  expect(await screen.findByText("Games 11–11 of 11")).toBeInTheDocument();
  await waitFor(() => expect(aborted).toBe(2));
  expect(screen.getByRole("article", { name: "Away 10 at Home U" })).toBeInTheDocument();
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
  expect(within(card).getByText(/Kickoff:/)).toHaveTextContent(new Date("2026-12-01T20:30:00Z").toLocaleString());
  expect(within(card).queryByText(/Conflicting kickoff times/)).not.toBeInTheDocument();
  expect(within(card).queryByText(/Schedule source last observed/)).not.toBeInTheDocument();
  expect(await within(within(card).getByRole("region", { name: "Moneyline comparison" })).findByText("17.2 / 28.5")).toBeInTheDocument();
  expect(within(card).queryByText(/MI: current analysis/)).not.toBeInTheDocument();
  expect(within(card).queryByText(/Current analysis after the conservative pregame cutoff/)).not.toBeInTheDocument();
  await userEvent.click(within(card).getByRole("button", { name: "View analysis" }));
  expect(within(card).getByText(/This analysis was computed after the conservative pregame cutoff/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Upcoming" }));
  expect(screen.getByDisplayValue("aWaY 10")).toBeInTheDocument();
  expect(screen.getByText("No teams match your search in this tab.")).toBeInTheDocument();
  await userEvent.clear(screen.getByLabelText("Search teams"));
  expect(screen.getByText("Games 1–10 of 11")).toBeInTheDocument();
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
  await waitFor(() => expect(within(screen.getByRole("region", { name: "Moneyline comparison" })).getAllByText("Loading…").length).toBeGreaterThan(0));
  await userEvent.click(screen.getByRole("button", { name: "Started" }));
  await waitFor(() => expect(aborted).toBe(1));
  expect(screen.queryByRole("article", { name: "Away U at Home U" })).not.toBeInTheDocument();
  expect(screen.getByRole("article", { name: "Started U at Home U" })).toBeInTheDocument();
});
