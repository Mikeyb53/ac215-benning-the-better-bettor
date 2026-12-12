import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import type { Preview, ScenarioRow } from "../subscriberApi";
import { SessionContext } from "../useSubscriberSession";
import { GameplanPreview } from "./GameplanPreview";

const game = { game_id: "source-1", mapping_status: "exact", home_team: "Home U", away_team: "Away U", commence_time: "2026-12-01T18:00:00Z" };
const quote = { bookmaker_key: "book-a", bookmaker_title: "Book A", snapshot_timestamp: "2026-11-29T18:00:00Z",
  home_spread: -3, away_spread: 3, home_spread_price: -110, away_spread_price: 110, home_h2h_price: -150, away_h2h_price: 130 };
const row: ScenarioRow = { key: "ml-a", canonical_contest_id: "canonical-1", market: "moneyline", quote,
  model_pick: "home", model_price: -150, baseline_pick: "home", baseline_label: "favorite", agreement: "agreement",
  freshness: "stale", no_wager_reason: null, conditional_net: { win: "0.6667", loss: "-1", push: null } };
const preview: Preview = { preview_id: "p", expires_at: "2026-12-01T17:00:00Z", notice: "Paper only",
  contests: {
    "canonical-1": { game },
    "canonical-2": { game: { ...game, game_id: "source-2", away_team: "Another U", commence_time: "2026-12-01T20:00:00Z" }, no_quote_reason: "No eligible pregame quotes." },
  },
  rows: [
    row,
    { ...row, key: "spread-a", market: "spread", model_pick: "away", model_price: 110 },
    { ...row, key: "ml-b", quote: { ...quote, bookmaker_key: "book-b", bookmaker_title: "Book B", home_h2h_price: null,
      home_spread: -10, away_spread: 10, home_spread_price: -105, away_spread_price: -120 } },
  ],
  summary: { all: { model_stake: 3, model_settled_rows: 0, model_net: null } },
  pagination: { next_offset: null, total_contests: 2 },
};

const session = { subscriber_id: "s", display_name: "subscriber", credential: "fixture", session_expires_at: 4_000_000_000 };
const context = { session, expired: false, start: vi.fn(), signOut: vi.fn() };
afterEach(() => { vi.unstubAllGlobals(); sessionStorage.clear(); });

it("saves reversed GameIntel projections and probabilities in market orientation", async () => {
  const save = vi.fn();
  const gi = {
    game_id: 1, home_team: "Away U", away_team: "Home U", start_date: game.commence_time,
    neutral_site: false, completed: false, odds: null, predicted_range_50: {},
    predicted_score: { "Home U": 19, "Away U": 27 },
    betting_analysis: { model_home_win_prob: 0.6, margin_sd: 15, predicted_margin_home: 8,
      spread: { home_spread: -3, edge_points: 5, pick: "Away U", pick_line: -3, cover_prob: 0.6, expected_value_per_$1: 0 },
      moneyline: null },
  };
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({
    game: { ...game, canonical_contest_id: "canonical-1" }, as_of: "2026-11-29T18:15:00Z",
    forecast: { prediction: null }, quotes: [],
  }))));
  render(<SessionContext.Provider value={context}><GameplanPreview preview={preview}
    selected={[{ row_key: "ml-a", side: "home" }]} toggle={vi.fn()} save={save} busy={false}
    giGames={[gi]} giModelWeight={0.5} /></SessionContext.Provider>);
  const card = screen.getByRole("article", { name: "Away U at Home U" });
  await userEvent.click(within(card).getByRole("button", { name: "Save paper plan for Away U at Home U" }));
  expect(save).toHaveBeenCalledWith("canonical-1", expect.objectContaining({
    gi: expect.objectContaining({ prediction: { home_points: 19, away_points: 27 },
      moneyline: { kind: "outcomes", values: { away: 0.6, home: 0.4, push: 0 } },
      spread: { "ml-a": expect.objectContaining({ side: "away" }) } }),
  }));
});

it("captures paired MI research values and spread probabilities for every selected book", async () => {
  const save = vi.fn();
  const gi = {
    game_id: 1, home_team: "Home U", away_team: "Away U", start_date: game.commence_time,
    neutral_site: false, completed: false, odds: null, predicted_range_50: {},
    predicted_score: { "Home U": 27, "Away U": 19 },
    betting_analysis: { model_home_win_prob: 0.6, margin_sd: 15, predicted_margin_home: 8,
      spread: { home_spread: -3, edge_points: 5, pick: "Home U", pick_line: -3, cover_prob: 0.6, expected_value_per_$1: 0 },
      moneyline: null },
  };
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({
    game: { ...game, canonical_contest_id: "canonical-1" }, as_of: "2026-11-29T18:15:00Z",
    forecast: { prediction: { home_points: 31, away_points: 20, home_margin: 11 },
      research_probability: { moneyline: { home: 0.62, away: 0.37, push: 0.01 } } },
    quotes: [
      { ...quote, research_cover_probability: { away: 0.4, home: 0.55, push: 0.05 } },
      { ...quote, bookmaker_key: "book-b", home_spread: -10, away_spread: 10,
        research_cover_probability: { away: 0.48, home: 0.5, push: 0.02 } },
    ],
  }))));
  render(<SessionContext.Provider value={context}><GameplanPreview preview={preview}
    selected={[{ row_key: "ml-a", side: "home" }, { row_key: "ml-b", side: "away" }]}
    toggle={vi.fn()} save={save} busy={false} giGames={[gi]} giModelWeight={0.5} /></SessionContext.Provider>);
  const card = screen.getByRole("article", { name: "Away U at Home U" });
  await within(card).findByRole("group", { name: "Liwei: Away U 37%, Home U 62%, push 1%" });
  await userEvent.click(within(card).getByRole("button", { name: "Save paper plan for Away U at Home U" }));
  expect(save).toHaveBeenCalledWith("canonical-1", expect.objectContaining({
    mi_as_of: "2026-11-29T18:15:00Z",
    gi: expect.objectContaining({ prediction: { home_points: 27, away_points: 19 },
      moneyline: { kind: "outcomes", values: { away: 0.4, home: 0.6, push: 0 } },
      spread: { "ml-a": expect.objectContaining({ kind: "partial", side: "home" }), "ml-b": expect.objectContaining({ kind: "partial", side: "away" }) } }),
    mi: { prediction: { home_points: 31, away_points: 20 },
      moneyline: { kind: "outcomes", values: { away: 0.37, home: 0.62, push: 0.01 } },
      spread: { "ml-a": { kind: "outcomes", values: { away: 0.4, home: 0.55, push: 0.05 } },
        "ml-b": { kind: "outcomes", values: { away: 0.48, home: 0.5, push: 0.02 } } } },
  }));
});

it("groups contests, shows both sides per bookmaker and retains MI selections", async () => {
  const toggle = vi.fn();
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false, settings: { model_weight: 0.5 } }));
    if (url === "/api/week") return new Response(JSON.stringify({ games: [{
      home_team: "Home U", away_team: "Away U", start_date: game.commence_time,
      predicted_score: { "Home U": 27, "Away U": 19 },
      betting_analysis: { model_home_win_prob: 0.6, margin_sd: 15, spread: { home_spread: -2.5, pick: "Home U", cover_prob: 0.55 } },
      home_colors: ["#ba0c2f", "#ffffff"], away_colors: ["#00274c", "#ffffff"],
    }] }));
    if (url.endsWith("source-1")) return new Response(JSON.stringify({
      game: { ...game, canonical_contest_id: "canonical-1" }, as_of: "2026-11-29T18:15:00Z",
      forecast: { research_probability: { moneyline: { home: 0.62, away: 0.37, push: 0.01 } } },
      quotes: [{ ...quote, research_cover_probability: { away: 0.4, home: 0.55, push: 0.05 } }],
    }));
    return new Response(JSON.stringify({ detail: "Analysis unavailable" }), { status: 503 });
  }));
  render(<SessionContext.Provider value={context}><GameplanPreview preview={preview} selected={[]} toggle={toggle} save={vi.fn()} busy={false} /></SessionContext.Provider>);

  const day = new Date(game.commence_time).toLocaleDateString(undefined, { weekday: "long", year: "numeric", month: "long", day: "numeric" });
  expect(screen.getAllByRole("heading", { name: day })).toHaveLength(1);
  const card = screen.getByRole("article", { name: "Away U at Home U" });
  expect(within(card).getAllByRole("heading", { name: "Away U at Home U" })).toHaveLength(1);
  const book = within(card).getByRole("region", { name: "Book A prices" });
  expect(within(card).queryByText(/Snapshot: stale/)).not.toBeInTheDocument();
  const disclaimer = screen.getByRole("region", { name: "Gameplan comparison notes" });
  expect(disclaimer).toHaveTextContent("Quotes may be stale.");
  expect(within(disclaimer).getByText("Disclaimer").closest("details")).not.toHaveAttribute("open");
  expect(within(disclaimer).getByText(/Quotes may be stale/)).not.toBeVisible();
  await userEvent.click(within(disclaimer).getByText("Disclaimer"));
  expect(within(disclaimer).getByText(/Quotes may be stale/)).toBeVisible();
  const mlPanel = within(book).getByRole("region", { name: "Moneyline comparison" });
  const spreadPanel = within(book).getByRole("region", { name: "Spread comparison" });
  const bars = within(mlPanel).getByRole("group", { name: "Moneyline probabilities" });
  expect(await within(bars).findByRole("group", { name: "Liwei: Away U 37%, Home U 62%, push 1%" })).toBeInTheDocument();
  expect(within(bars).getByRole("group", { name: "Mike: Away U 40%, Home U 60%, push 0%" })).toBeInTheDocument();
  expect(within(bars).getByRole("group", { name: /Pavlos: Away U 42%, Home U 58%/ })).toBeInTheDocument();
  const giSpread = within(spreadPanel).getByRole("group", { name: /Mike: Home U covers 58%, not cover 42% \(continuous approximation; pushes not modeled\)/ });
  expect(giSpread.querySelectorAll("rect")[0]).toHaveAttribute("fill", "#00274c");
  expect(giSpread.querySelectorAll("rect")[1]).toHaveAttribute("fill", "#ba0c2f");
  expect(within(spreadPanel).getByRole("group", { name: /Liwei: Away U 40%, Home U 55%, push 5%/ })).toBeInTheDocument();
  const segments = within(bars).getByRole("group", { name: /Pavlos: Away U/ }).querySelectorAll("rect");
  expect(segments[0]).toHaveAttribute("fill", "#00274c");
  expect(segments[1]).toHaveAttribute("fill", "#ba0c2f");
  const away = within(mlPanel).getByRole("row", { name: /Away U/ });
  const home = within(mlPanel).getByRole("row", { name: /Home U/ });
  expect(away).toHaveTextContent("+130");
  expect(within(spreadPanel).getByRole("row", { name: /Away U/ })).toHaveTextContent("+3");
  expect(within(spreadPanel).getByRole("row", { name: /Away U/ })).toHaveTextContent("+110");
  expect(away).toHaveTextContent("$1.30 / $-1.00");
  expect(home).toHaveTextContent("$0.67 / $-1.00");
  await userEvent.click(within(book).getByRole("checkbox", { name: "Spread: Away U · $1 paper" }));
  expect(toggle).toHaveBeenCalledWith("spread-a", "away");
  expect(within(card).getAllByRole("checkbox")).toHaveLength(4);
  await userEvent.selectOptions(within(card).getByLabelText("Bookmaker"), "book-b");
  const bookB = within(card).getByRole("region", { name: "Book B prices" });
  const switchedGi = within(bookB).getByRole("group", { name: /Mike: Away U covers 53%, not cover 47%/ });
  expect(switchedGi.querySelectorAll("rect")[0]).toHaveAttribute("fill", "#00274c");
  expect(switchedGi.querySelectorAll("rect")[1]).toHaveAttribute("fill", "#ba0c2f");
  expect(within(within(bookB).getByRole("region", { name: "Moneyline comparison" })).queryByRole("group", { name: "Pavlos: unavailable" })).not.toBeInTheDocument();
  expect(within(within(bookB).getByRole("region", { name: "Spread comparison" })).queryByRole("group", { name: "Liwei: unavailable" })).not.toBeInTheDocument();
  expect(within(screen.getByRole("region", { name: "Gameplan comparison notes" })).getByText(/No eligible pregame quotes/)).toBeInTheDocument();
  expect(await screen.findByText(/Liwei probability unavailable: Analysis unavailable/)).toBeInTheDocument();
});

it("rejects mismatched MI identities and loads GI with the subscriber session", async () => {
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: true }));
    if (url === "/api/week") {
      expect(new Headers(init?.headers).get("Authorization")).toBe("Bearer fixture");
      return new Response(JSON.stringify({ games: [] }));
    }
    return new Response(JSON.stringify({ game: { canonical_contest_id: "wrong" }, forecast: {} }));
  });
  vi.stubGlobal("fetch", fetcher);
  render(<SessionContext.Provider value={context}><GameplanPreview preview={preview} selected={[]} toggle={vi.fn()} save={vi.fn()} busy={false} /></SessionContext.Provider>);
  expect(await screen.findAllByText(/Game identity does not match the preview/)).toHaveLength(2);
  await waitFor(() => expect(fetcher.mock.calls.some(([url]) => url === "/api/week")).toBe(true));
  expect(screen.queryByRole("heading", { name: "Enter the access code" })).not.toBeInTheDocument();
  expect(screen.queryByRole("group", { name: "Mike: unavailable" })).not.toBeInTheDocument();
  expect(screen.queryByRole("group", { name: "Liwei: unavailable" })).not.toBeInTheDocument();
});

it("separates local dates and never invents missing prices or no-vig probabilities", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: true }));
    return new Response(JSON.stringify({ detail: "Not available" }), { status: 404 });
  }));
  const secondGame = { ...game, away_team: "Second U", commence_time: "2026-12-03T18:00:00Z", mapping_status: "ambiguous" };
  const missingQuote = { ...quote, away_h2h_price: null, away_spread: null, away_spread_price: null };
  const data: Preview = { ...preview, contests: { "canonical-1": { game }, "canonical-2": { game: secondGame } },
    rows: [{ ...row, quote: missingQuote, model_pick: null, model_price: null, no_wager_reason: "No eligible pick" }] };
  render(<SessionContext.Provider value={context}><GameplanPreview preview={data} selected={[]} toggle={vi.fn()} save={vi.fn()} busy={false} /></SessionContext.Provider>);
  const day = (value: string) => new Date(value).toLocaleDateString(undefined, { weekday: "long", year: "numeric", month: "long", day: "numeric" });
  expect(screen.getByRole("heading", { name: day(game.commence_time) })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: day(secondGame.commence_time) })).toBeInTheDocument();
  const book = screen.getByRole("region", { name: "Book A prices" });
  const away = within(within(book).getByRole("region", { name: "Moneyline comparison" })).getByRole("row", { name: /Away U/ });
  expect(within(away).getAllByText("—")).toHaveLength(1);
  expect(away).toHaveTextContent("— / —");
  expect(within(book).getByRole("checkbox", { name: "Moneyline: Away U · $1 paper" })).toBeDisabled();
  expect(await screen.findByText(/No verified game identifier/)).toBeInTheDocument();
});

it("does not apply an MI spread estimate to a different bookmaker line", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false }));
    if (url === "/api/week") return new Response(JSON.stringify({ games: [] }));
    return new Response(JSON.stringify({
      game: { canonical_contest_id: "canonical-1" }, forecast: {},
      quotes: [{ ...quote, home_spread: -4, away_spread: 4, research_cover_probability: { away: 0.4, home: 0.55, push: 0.05 } }],
    }));
  }));
  const data = { ...preview, contests: { "canonical-1": { game } }, rows: [row] };
  render(<SessionContext.Provider value={context}><GameplanPreview preview={data} selected={[]} toggle={vi.fn()} save={vi.fn()} busy={false} /></SessionContext.Provider>);
  const spread = screen.getByRole("region", { name: "Spread comparison" });
  await waitFor(() => expect(within(spread).queryByRole("group", { name: "Liwei: loading" })).not.toBeInTheDocument());
  expect(within(spread).queryByRole("group", { name: /^MI:/ })).not.toBeInTheDocument();
});

it("moves incomplete cards to the bottom of their date after loading and reorders on bookmaker change", async () => {
  const gameFor = (number: number, date: string) => ({
    ...game, game_id: `source-${number}`, away_team: `Away ${number}`, home_team: `Home ${number}`, commence_time: date,
  });
  const games = [
    gameFor(1, "2026-12-01T18:00:00Z"),
    gameFor(2, "2026-12-01T19:00:00Z"),
    gameFor(3, "2026-12-01T20:00:00Z"),
    gameFor(4, "2026-12-02T18:00:00Z"),
  ];
  const data: Preview = { ...preview, contests: Object.fromEntries(games.map((item, index) => [`canonical-${index + 1}`, { game: item }])),
    rows: [
      ...games.map((_, index) => ({ ...row, key: `ml-${index + 1}`, canonical_contest_id: `canonical-${index + 1}` })),
      { ...row, key: "book-b-2", canonical_contest_id: "canonical-2", quote: { ...quote, bookmaker_key: "book-b", bookmaker_title: "Book B", home_h2h_price: null } },
    ] };
  let releaseSecond!: () => void;
  const pendingSecond = new Promise<void>((resolve) => { releaseSecond = resolve; });
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false, settings: { model_weight: 0.5 } }));
    if (url === "/api/week") return new Response(JSON.stringify({ games: games.slice(1).map((item) => ({
      ...item, start_date: item.commence_time,
      predicted_score: { [item.home_team]: 27, [item.away_team]: 19 },
      betting_analysis: { model_home_win_prob: 0.6, margin_sd: 15, spread: { home_spread: -3, pick: item.away_team, cover_prob: 0.55 } },
    })) }));
    const number = Number(url.match(/source-(\d+)$/)?.[1]);
    if (number === 2) await pendingSecond;
    return new Response(JSON.stringify({ game: { canonical_contest_id: `canonical-${number}` },
      forecast: { research_probability: { moneyline: { away: 0.4, home: 0.6, push: 0 } } },
      quotes: [{ ...quote, research_cover_probability: { away: 0.4, home: 0.6, push: 0 } }] }));
  }));
  render(<SessionContext.Provider value={context}><GameplanPreview preview={data} selected={[]} toggle={vi.fn()} save={vi.fn()} busy={false} /></SessionContext.Provider>);
  const names = () => screen.getAllByRole("article").map((card) => card.getAttribute("aria-label"));
  expect(names()).toEqual(["Away 1 at Home 1", "Away 2 at Home 2", "Away 3 at Home 3", "Away 4 at Home 4"]);
  expect((await screen.findAllByRole("group", { name: "Liwei: loading" })).length).toBeGreaterThan(0);
  releaseSecond();
  await waitFor(() => expect(names()).toEqual(["Away 2 at Home 2", "Away 3 at Home 3", "Away 1 at Home 1", "Away 4 at Home 4"]));
  const secondCard = screen.getByRole("article", { name: "Away 2 at Home 2" });
  await userEvent.selectOptions(within(secondCard).getByLabelText("Bookmaker"), "book-b");
  expect(names()).toEqual(["Away 3 at Home 3", "Away 1 at Home 1", "Away 2 at Home 2", "Away 4 at Home 4"]);
  await userEvent.selectOptions(within(secondCard).getByLabelText("Bookmaker"), "book-a");
  expect(names()).toEqual(["Away 2 at Home 2", "Away 3 at Home 3", "Away 1 at Home 1", "Away 4 at Home 4"]);
});

it("uses matched Gameintel names and helmets in the header and MI names in details", async () => {
  const marketGame = { ...game, away_team: "Away U Eagles", home_team: "Home U Wildcats" };
  const data: Preview = { ...preview, contests: { "canonical-1": { game: marketGame } }, rows: [row] };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false }));
    if (url === "/api/week") return new Response(JSON.stringify({ games: [{
      away_team: "Away U", home_team: "Home U", start_date: game.commence_time,
      away_colors: ["#00274c", "#ffcb05"], home_colors: ["#ba0c2f", "#ffffff"],
      betting_analysis: { model_home_win_prob: 0.6 },
    }] }));
    return new Response(JSON.stringify({ game: { ...marketGame, canonical_contest_id: "canonical-1" }, forecast: {} }));
  }));
  render(<SessionContext.Provider value={context}><GameplanPreview preview={data} selected={[]} toggle={vi.fn()} save={vi.fn()} busy={false} /></SessionContext.Provider>);
  const card = screen.getByRole("article", { name: "Away U Eagles at Home U Wildcats" });
  const heading = await within(card).findByRole("heading", { name: "Away U at Home U" });
  const helmets = heading.querySelectorAll("svg");
  expect(helmets).toHaveLength(2);
  expect(helmets[0].querySelector("g > path:first-child")).toHaveAttribute("fill", "#00274c");
  expect(helmets[0].querySelector("g > path:nth-child(2)")).toHaveAttribute("stroke", "#ffcb05");
  expect(helmets[1].querySelector("g > path:first-child")).toHaveAttribute("fill", "#ba0c2f");
  expect(helmets[1].querySelector("g")).toHaveAttribute("transform", "translate(64 0) scale(-1 1)");
  expect(within(card).queryByText(/MI contest:/)).not.toBeInTheDocument();
  const book = within(card).getByRole("region", { name: "Book A prices" });
  expect(within(book).getAllByRole("row", { name: /Away U Eagles/ })).toHaveLength(2);
  expect(within(book).getByRole("checkbox", { name: "Moneyline: Home U Wildcats · $1 paper" })).toBeInTheDocument();
});

it("uses MI names and neutral helmets without a Gameintel match", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: false }));
    if (url === "/api/week") return new Response(JSON.stringify({ games: [] }));
    return new Response(JSON.stringify({ detail: "Not available" }), { status: 404 });
  }));
  render(<SessionContext.Provider value={context}><GameplanPreview preview={preview} selected={[]} toggle={vi.fn()} save={vi.fn()} busy={false} /></SessionContext.Provider>);
  const card = screen.getByRole("article", { name: "Away U at Home U" });
  const heading = within(card).getByRole("heading", { name: "Away U at Home U" });
  expect(Array.from(heading.querySelectorAll("svg g > path:first-child"), (path) => path.getAttribute("fill")))
    .toEqual(["#D9CDB9", "#D9CDB9"]);
  expect(within(card).queryByText(/MI contest:/)).not.toBeInTheDocument();
  expect(await within(screen.getByRole("region", { name: "Gameplan comparison notes" }))
    .findByText(/Away U at Home U: Liwei probability unavailable/)).toBeInTheDocument();
});
