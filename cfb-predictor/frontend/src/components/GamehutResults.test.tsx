import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import type { Plan, Quote, ScenarioRow } from "../subscriberApi";
import { SessionContext } from "../useSubscriberSession";
import { GamehutResults } from "./GamehutResults";

const game = { game_id: "source-1", mapping_status: "exact", home_team: "Home U", away_team: "Away U", commence_time: "2026-12-01T18:00:00Z" };
const frozen: Quote = { snapshot_id: 1, bookmaker_key: "saved", snapshot_timestamp: "2026-11-25T18:00:00Z",
  home_spread: -2, away_spread: 2, home_spread_price: -110, away_spread_price: -105, home_h2h_price: -150, away_h2h_price: 130 };
const current: Quote = { ...frozen, bookmaker_key: "new", bookmaker_title: "New Book", snapshot_timestamp: "2026-11-29T18:00:00Z",
  home_spread: -6, away_spread: 6, home_h2h_price: -200, away_h2h_price: 170 };
const row: ScenarioRow = { key: "r", canonical_contest_id: "canonical", market: "moneyline", quote: frozen,
  model_pick: "home", model_price: -150, baseline_pick: "home", baseline_label: "Unique moneyline favorite", agreement: "agreement",
  freshness: "stale", no_wager_reason: null, conditional_net: { win: "0.66", loss: "-1", push: null },
  model_actual: "win", model_net: "0.66", result_identity_method: "exact_source_ids",
  result_provenance: { completed: true, mapping_status: "exact", away_score: 21, home_score: 24 } };
const plan: Plan = { plan_id: "p", name: "Test", created_at: "2026-11-25T18:00:00Z", summary: { all: { model_stake: 1, model_settled_rows: 1, model_net: "0.66" } },
  payload: { preview_id: "preview", expires_at: "2026-11-26T18:00:00Z", notice: "Paper only",
    contests: { canonical: { game, projection: { forecast: { home_points: 28, away_points: 24, home_margin: 4 } } } },
    rows: [row], summary: { all: { model_stake: 1, model_settled_rows: 1, model_net: "0.66" } }, pagination: { next_offset: null, total_contests: 1 } } };
const context = { session: { subscriber_id: "s", display_name: "subscriber", credential: "fixture", session_expires_at: 4_000_000_000 }, expired: false, start: vi.fn(), signOut: vi.fn() };
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

function expand() {
  fireEvent.click(screen.getByRole("button", { name: "Expand Away U at Home U" }));
}

it("starts compact, shows the final and toggles the detailed card and agreement animation", () => {
  const savedOnly: Plan = { ...plan, payload: { ...plan.payload, contests: {
    canonical: { ...plan.payload.contests.canonical, game: { ...game, mapping_status: "ambiguous_identity" } },
  } } };
  render(<SessionContext.Provider value={context}><GamehutResults plan={savedOnly} /></SessionContext.Provider>);
  const card = screen.getByRole("article", { name: "Away U at Home U" });
  const toggle = within(card).getByRole("button", { name: "Expand Away U at Home U" });
  expect(toggle).toHaveAttribute("aria-expanded", "false");
  const compact = within(card).getByRole("img", { name: "Moneyline: 3 agreement edges" });
  expect(compact).not.toHaveAccessibleDescription(/Mike:/);
  expect(within(compact).queryByText("Unavailable")).not.toBeInTheDocument();
  expect(compact).toHaveAccessibleDescription(/Liwei: Home U, probability unavailable/);
  expect(compact).toHaveAccessibleDescription(/Raima: Home U, 21.0 \/ 24.0/);
  expect(compact.querySelectorAll(".agreement-edge-animated")).toHaveLength(3);
  expect(within(card).queryByRole("table", { name: "Saved paper results · frozen quotes" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("checkbox", { name: "Animate agreement" }));
  expect(compact.querySelectorAll(".agreement-edge-animated")).toHaveLength(0);
  fireEvent.click(toggle);
  expect(within(card).getByRole("button", { name: "Collapse Away U at Home U" })).toHaveAttribute("aria-expanded", "true");
  expect(within(card).getByRole("table", { name: "Saved paper results · frozen quotes" })).toBeInTheDocument();
  expect(within(card).getByRole("img", { name: "Moneyline: 3 agreement edges" }).querySelectorAll(".agreement-edge-animated")).toHaveLength(0);
  fireEvent.click(within(card).getByRole("button", { name: "Collapse Away U at Home U" }));
  expect(within(card).queryByRole("table", { name: "Saved paper results · frozen quotes" })).not.toBeInTheDocument();
});

it("colors saved names and compact and expanded result helmets from matched teams", () => {
  const savedOnly: Plan = { ...plan, payload: { ...plan.payload, contests: {
    canonical: { ...plan.payload.contests.canonical, game: { ...game, away_team: "Away U Eagles", mapping_status: "ambiguous_identity" } },
  } } };
  render(<SessionContext.Provider value={context}><GamehutResults plan={savedOnly}
    teamColors={{ "Home U": ["#ba0c2f", "#ffffff"], "Away U": ["#00274c", "#ffcb05"],
      "Away State": ["#ff0000", "#000000"] }} /></SessionContext.Provider>);
  const card = screen.getByRole("article", { name: "Away U Eagles at Home U" });
  const heading = within(card).getByRole("heading", { name: "Away U Eagles at Home U" });
  const helmets = heading.querySelectorAll("svg");
  expect(helmets[0].querySelector("g > path:first-child")).toHaveAttribute("fill", "#00274c");
  expect(helmets[0].querySelector("g > path:nth-child(2)")).toHaveAttribute("stroke", "#ffcb05");
  expect(helmets[1].querySelector("g > path:first-child")).toHaveAttribute("fill", "#ba0c2f");
  expect(helmets[1].querySelector("g > path:nth-child(2)")).toHaveAttribute("stroke", "#ffffff");
  fireEvent.click(within(card).getByRole("button", { name: "Expand Away U Eagles at Home U" }));
  const diagram = within(card).getByRole("img", { name: "Moneyline: 3 agreement edges" });
  expect(diagram.querySelector("g > svg > svg g > path:first-child")).toHaveAttribute("fill", "#ba0c2f");
});

it("uses the shortest previous match when a later word eliminates all candidates", () => {
  const savedOnly: Plan = { ...plan, payload: { ...plan.payload, contests: {
    canonical: { ...plan.payload.contests.canonical, game: { ...game, away_team: "Away Eagles", mapping_status: "ambiguous_identity" } },
  } } };
  render(<SessionContext.Provider value={context}><GamehutResults plan={savedOnly}
    teamColors={{ "Away State": ["#ff0000", "#000000"], Away: ["#00274c", "#ffcb05"] }} /></SessionContext.Provider>);
  const heading = screen.getByRole("heading", { name: "Away Eagles at Home U" });
  const helmets = heading.querySelectorAll("svg");
  expect(helmets[0].querySelector("g > path:first-child")).toHaveAttribute("fill", "#00274c");
  expect(helmets[0].querySelector("g > path:nth-child(2)")).toHaveAttribute("stroke", "#ffcb05");
});

it("groups cards by local date and does not substitute current cover estimates for saved MI probabilities", () => {
  const nextGame = { ...game, away_team: "Other U", commence_time: "2026-12-03T18:00:00Z", mapping_status: "ambiguous_identity" };
  const multi: Plan = { ...plan, payload: { ...plan.payload, contests: {
    later: { game: nextGame },
    canonical: { ...plan.payload.contests.canonical, game: { ...game, mapping_status: "ambiguous_identity" } },
  }, rows: [{ ...row, quote: { ...frozen, research_cover_probability: { away: 0.8, home: 0.2, push: 0 } } }] } };
  render(<SessionContext.Provider value={context}><GamehutResults plan={multi} /></SessionContext.Provider>);
  const cards = screen.getAllByRole("article");
  expect(cards[0]).toHaveAccessibleName("Away U at Home U");
  expect(cards[1]).toHaveAccessibleName("Other U at Home U");
  expect(screen.getByRole("heading", { name: new Date(game.commence_time).toLocaleDateString(undefined,
    { weekday: "long", year: "numeric", month: "long", day: "numeric" }) })).toBeInTheDocument();
  expect(within(cards[0]).getByRole("img", { name: "Spread: 3 agreement edges" }))
    .toHaveAccessibleDescription(/Liwei: Home U, probability unavailable/);
  expect(within(cards[1]).getByRole("img", { name: "Moneyline: 0 agreement edges" }))
    .toHaveAccessibleDescription(/Raima: Unavailable, Final unavailable/);
});

it("shows both saved wager sides and outcomes independently of the frozen model pick", () => {
  const manual: Plan = { ...plan, payload: { ...plan.payload, contests: {
    canonical: { ...plan.payload.contests.canonical, game: { ...game, mapping_status: "ambiguous_identity" } },
  }, rows: [
    { ...row, wager_pick: "home", wager_price: -150, wager_actual: "win", wager_net: "0.66" },
    { ...row, key: "spread", market: "spread", wager_pick: "away", wager_price: -105, wager_actual: "push", wager_net: "0" },
    { ...row, wager_pick: "away", wager_price: 130, wager_actual: "loss", wager_net: "-1" },
  ] } };
  render(<SessionContext.Provider value={context}><GamehutResults plan={manual} /></SessionContext.Provider>);
  expand();
  const table = screen.getByRole("table", { name: "Saved paper results · frozen quotes" });
  const tableRows = within(table).getAllByRole("row");
  expect(tableRows).toHaveLength(4);
  expect(tableRows[1]).toHaveTextContent("MoneylineHome Usaved—-150win$0.66");
  expect(tableRows[2]).toHaveTextContent("MoneylineAway Usaved—+130loss$-1.00");
  expect(tableRows[3]).toHaveTextContent("SpreadAway Usaved+2-105push$0.00");
  expect(within(table).queryByText(/MI\/baseline/)).not.toBeInTheDocument();
  expect(screen.getByRole("img", { name: "Moneyline: 3 agreement edges" })).toHaveAccessibleDescription(/Liwei pick: Home U/);
});

it("compares the verified final and frozen forecast to selectable current and saved quotes", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({
    game: { ...game, canonical_contest_id: "canonical" }, quotes: [current, { ...current, bookmaker_key: "older", snapshot_timestamp: "2026-11-28T18:00:00Z" }],
  }))));
  render(<SessionContext.Provider value={context}><GamehutResults plan={plan} /></SessionContext.Provider>);
  expand();
  const card = screen.getByRole("article", { name: "Away U at Home U" });
  const select = within(card).getByLabelText("Comparison bookmakers");
  await within(card).findByText("Current: New Book · " + new Date(current.snapshot_timestamp).toLocaleString());
  expect(select).toHaveValue("current-new");
  const moneyline = within(card).getByRole("img", { name: "Moneyline: 3 agreement edges" });
  expect(moneyline).not.toHaveAccessibleDescription(/Mike pick:/);
  expect(moneyline).toHaveAccessibleDescription(/Raima result: Home U, 21.0 \/ 24.0/);
  expect(moneyline).toHaveAccessibleDescription(/bookmaker moneyline: \+170 \/ -200/);
  const spreadDiagram = within(card).getByRole("img", { name: "Spread: 1 agreement edges" });
  expect(spreadDiagram).toHaveAccessibleDescription(/Liwei pick: Away U/);
  expect(spreadDiagram).toHaveAccessibleDescription(/Raima result: Away U, \+3.0 \/ -3.0 Total: 45.0/);
  const table = within(card).getByRole("table", { name: "Saved paper results · frozen quotes" });
  expect(within(table).getAllByRole("row")[1]).toHaveTextContent("MoneylineHome UModel picksaved—-150win$0.66");
  await userEvent.selectOptions(select, "saved-saved-1");
  const savedSpread = within(card).getByRole("img", { name: "Spread: 3 agreement edges" });
  expect(savedSpread).toHaveAccessibleDescription(/Liwei pick: Home U/);
  expect(savedSpread).toHaveAccessibleDescription(/Raima result: Home U/);
  expect(within(table).getAllByRole("row")[1]).toHaveTextContent("MoneylineHome UModel picksaved—-150win$0.66");
});

it.each([
  [-3.5, 1, "Baylor", 80],
  [-2.5, 1, "Houston", 240],
  [-3, 0, "Push", null],
  [null, 0, "Line unavailable", null],
] as const)("uses the selected spread %s for the final cover and agreement", (line, edges, result, fromX) => {
  const contestGame = { ...game, home_team: "Houston", away_team: "Baylor", mapping_status: "ambiguous_identity" };
  const fixture: Plan = { ...plan, payload: { ...plan.payload,
    contests: { canonical: { game: contestGame, projection: { forecast: { home_points: 24.4, away_points: 22, home_margin: 2.4 } } } },
    rows: [{ ...row, quote: { ...frozen, home_spread: line, away_spread: line === null ? null : -line } }],
  } };
  render(<SessionContext.Provider value={context}><GamehutResults plan={fixture} /></SessionContext.Provider>);
  const card = screen.getByRole("article", { name: "Baylor at Houston" });
  const compact = within(card).getByRole("img", { name: `Spread: ${edges} agreement edges` });
  expect(compact).toHaveAccessibleDescription(new RegExp(`Raima: ${result}, \\+3\\.0 / -3\\.0 Total: 45\\.0`));
  fireEvent.click(within(card).getByRole("button", { name: "Expand Baylor at Houston" }));
  const spreadDiagram = within(card).getByRole("img", { name: `Spread: ${edges} agreement edges` });
  expect(spreadDiagram).toHaveAccessibleDescription(new RegExp(`Raima result: ${result}, \\+3\\.0 / -3\\.0 Total: 45\\.0`));
  const lines = spreadDiagram.querySelectorAll("line.agreement-edge-animated");
  expect(lines).toHaveLength(edges);
  if (fromX !== null) {
    expect(lines[0]).toHaveAttribute("x1", String(fromX));
    expect(lines[0]).toHaveAttribute("x2", "160");
  }
  expect(within(card).getByRole("img", { name: "Moneyline: 3 agreement edges" }))
    .toHaveAccessibleDescription(/Raima result: Houston/);
});

it("shows only saved MI research probabilities and the projection they belong to", async () => {
  const saved: Plan = { ...plan, payload: { ...plan.payload, contests: {
    canonical: { ...plan.payload.contests.canonical, game: { ...game, mapping_status: "ambiguous_identity" },
      comparison_snapshot: {
        contest_id: "canonical",
        gi: { prediction: null, moneyline: null, spread: {} },
        mi: { prediction: { away_points: 35, home_points: 21 },
          moneyline: { kind: "outcomes", values: { away: 0.7, home: 0.29, push: 0.01 } },
          spread: { r: { kind: "outcomes", values: { away: 0.8, home: 0.15, push: 0.05 } } } },
        mi_as_of: "2026-11-25T18:00:00Z",
      } },
  } } };
  render(<SessionContext.Provider value={context}><GamehutResults plan={saved} /></SessionContext.Provider>);
  expect(screen.getByText(/Liwei comparison: saved research projection/)).toBeInTheDocument();
  const compact = screen.getByRole("img", { name: "Moneyline: 1 agreement edges" });
  expect(compact).toHaveAccessibleDescription(/Liwei: Away U, Away U 70%, Home U 29%, push 1%/);
  expect(compact).not.toHaveAccessibleDescription(/Mike:/);
  expect(screen.getByRole("img", { name: "Spread: 1 agreement edges" }))
    .toHaveAccessibleDescription(/Liwei: Away U, Away U 80%, Home U 15%, push 5%/);
  expand();
  const diagram = screen.getByRole("img", { name: "Moneyline: 1 agreement edges" });
  expect(diagram).toHaveAccessibleDescription(/Liwei pick: Away U, projected scores: 35.0 \/ 21.0/);
  expect(diagram).toHaveAccessibleDescription(/Liwei: Away U 70%, Home U 29%, push 1%/);
  expect(diagram).not.toHaveAccessibleDescription(/GI/);
});

it("shows Mike's frozen projection and probabilities only for the matching saved quote", async () => {
  const saved: Plan = { ...plan, payload: { ...plan.payload, contests: {
    canonical: { ...plan.payload.contests.canonical, comparison_snapshot: {
      contest_id: "canonical",
      gi: { prediction: { away_points: 20, home_points: 25 },
        moneyline: { kind: "outcomes", values: { away: 0.3, home: 0.7, push: 0 } },
        spread: { r: { kind: "partial", side: "home", probability: 0.62, continuousApproximation: true } } },
      mi: { prediction: null, moneyline: null, spread: {} }, mi_as_of: null,
    } },
  } } };
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({
    game: { ...game, canonical_contest_id: "canonical" }, quotes: [current],
  }))));
  render(<SessionContext.Provider value={context}><GamehutResults plan={saved} /></SessionContext.Provider>);
  await waitFor(() => expect(screen.getByRole("img", { name: /Moneyline: .* agreement edges/ }))
    .toHaveAccessibleDescription(/Mike: Home U, Away U 30%, Home U 70%, push 0%/));
  expect(screen.getByRole("img", { name: /Spread: .* agreement edges/ }))
    .toHaveAccessibleDescription(/Mike: Away U, probability unavailable/);
  expand();
  await screen.findByText("Current: New Book · " + new Date(current.snapshot_timestamp).toLocaleString());
  expect(screen.getByRole("img", { name: /Moneyline: .* agreement edges/ }))
    .toHaveAccessibleDescription(/Mike pick: Home U, projected scores: 20.0 \/ 25.0/);
  expect(screen.getByRole("img", { name: /Spread: .* agreement edges/ }))
    .toHaveAccessibleDescription(/Mike: probability unavailable/);
  await userEvent.selectOptions(screen.getByLabelText("Comparison bookmakers"), "saved-saved-1");
  expect(screen.getByRole("img", { name: /Spread: .* agreement edges/ }))
    .toHaveAccessibleDescription(/Mike: Home U covers 62%, not cover 38% \(continuous approximation; pushes not modeled\)/);
});

it("does not apply saved spread probabilities to a different current quote", async () => {
  const saved: Plan = { ...plan, payload: { ...plan.payload, contests: {
    canonical: { ...plan.payload.contests.canonical, comparison_snapshot: {
      contest_id: "canonical",
      gi: { prediction: null, moneyline: null, spread: {} },
      mi: { prediction: { away_points: 24, home_points: 28 },
        moneyline: { kind: "outcomes", values: { away: 0.4, home: 0.6, push: 0 } },
        spread: { r: { kind: "outcomes", values: { away: 0.3, home: 0.7, push: 0 } } } },
      mi_as_of: "2026-11-25T18:00:00Z",
    } },
  } } };
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({
    game: { ...game, canonical_contest_id: "canonical" }, quotes: [current],
  }))));
  render(<SessionContext.Provider value={context}><GamehutResults plan={saved} /></SessionContext.Provider>);
  expand();
  await screen.findByText("Current: New Book · " + new Date(current.snapshot_timestamp).toLocaleString());
  expect(screen.getByRole("img", { name: "Spread: 1 agreement edges" }))
    .toHaveAccessibleDescription(/Liwei: probability unavailable/);
  await userEvent.selectOptions(screen.getByLabelText("Comparison bookmakers"), "saved-saved-1");
  expect(screen.getByRole("img", { name: "Spread: 3 agreement edges" }))
    .toHaveAccessibleDescription(/Liwei: Away U 30%, Home U 70%, push 0%/);
});

it("uses saved quotes when current identity mismatches and never treats unverified scores as final", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({
    game: { ...game, canonical_contest_id: "other" }, quotes: [current],
  }))));
  const unverified: Plan = { ...plan, payload: { ...plan.payload, rows: [{ ...row, result_identity_method: null }] } };
  render(<SessionContext.Provider value={context}><GamehutResults plan={unverified} /></SessionContext.Provider>);
  expand();
  expect(await screen.findByText(/Current game identity does not match/)).toBeInTheDocument();
  const card = screen.getByRole("article", { name: "Away U at Home U" });
  expect(within(card).queryByText(/Current quotes unavailable/)).not.toBeInTheDocument();
  expect(screen.getByRole("region", { name: "Current quote issues for Test" }))
    .toHaveTextContent("Away U at Home U: Current quotes unavailable: Current game identity does not match the saved contest. Saved quotes remain available.");
  expect(screen.getByLabelText("Comparison bookmakers")).toHaveValue("saved-saved-1");
  expect(screen.getByRole("img", { name: "Moneyline: 1 agreement edges" })).toHaveAccessibleDescription(/Raima result: Unavailable, Final unavailable/);
  expect(screen.queryByText("21.0 / 24.0")).not.toBeInTheDocument();
});

it.each([
  [503, "Gameday intelligence is temporarily unavailable."],
  [404, "Eligible game not found."],
])("uses saved quotes without a notice when current quotes return %s", async (status, detail) => {
  const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail }), { status })));
  render(<SessionContext.Provider value={context}><GamehutResults plan={plan} /></SessionContext.Provider>);
  const card = screen.getByRole("article", { name: "Away U at Home U" });
  await waitFor(() => expect(within(card).queryByRole("status")).not.toBeInTheDocument());
  expect(screen.queryByRole("region", { name: "Current quote issues for Test" })).not.toBeInTheDocument();
  expect(screen.queryByText(detail)).not.toBeInTheDocument();
  expand();
  expect(screen.getByLabelText("Comparison bookmakers")).toHaveValue("saved-saved-1");
  expect(warn).toHaveBeenCalledTimes(status === 503 ? 1 : 0);
  warn.mockRestore();
});

it("reports unexpected quote failures outside the game card", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: "Unexpected failure." }), { status: 500 })));
  render(<SessionContext.Provider value={context}><GamehutResults plan={plan} /></SessionContext.Provider>);
  expect(await screen.findByRole("region", { name: "Current quote issues for Test" })).toHaveTextContent("Unexpected failure.");
});

it("uses saved quotes without a notice when the current quote list is empty", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({
    game: { ...game, canonical_contest_id: "canonical" }, quotes: [],
  }))));
  render(<SessionContext.Provider value={context}><GamehutResults plan={plan} /></SessionContext.Provider>);
  const card = screen.getByRole("article", { name: "Away U at Home U" });
  await waitFor(() => expect(within(card).queryByRole("status")).not.toBeInTheDocument());
  expect(screen.queryByText(/No current bookmaker quotes/)).not.toBeInTheDocument();
  expand();
  expect(screen.getByLabelText("Comparison bookmakers")).toHaveValue("saved-saved-1");
});

it("shows a verified tie without assigning agreement and preserves pending plans with no frozen forecast", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: "Eligible game not found." }), { status: 404 })));
  const tied: Plan = { ...plan, payload: { ...plan.payload,
    contests: { canonical: { game } },
    rows: [{ ...row, model_actual: "unresolved", model_net: null, result_identity_method: "composite_teams_and_date_within_one_day",
      result_provenance: { completed: true, identity_mapping_status: "reconciled", home_score: 21, away_score: 21 } }],
  } };
  render(<SessionContext.Provider value={context}><GamehutResults plan={tied} /></SessionContext.Provider>);
  expand();
  await waitFor(() => expect(screen.queryByRole("status")).not.toBeInTheDocument());
  expect(screen.queryByText(/Eligible game not found/)).not.toBeInTheDocument();
  expect(screen.getByRole("img", { name: "Moneyline: 0 agreement edges" })).toHaveAccessibleDescription(/Raima result: Tie, 21.0 \/ 21.0/);
  expect(screen.getByRole("img", { name: "Spread: 0 agreement edges" })).toHaveAccessibleDescription(/Raima result: Away U, 0.0 \/ 0.0 Total: 42.0/);
  expect(within(screen.getByRole("table")).getAllByRole("row")[1]).toHaveTextContent("unresolvedNot settled");
});

it.each([
  ["pending", { ...row.result_provenance, completed: false }],
  ["ambiguous identity", { ...row.result_provenance, mapping_status: "ambiguous_identity" }],
  ["missing score", { ...row.result_provenance, home_score: null }],
  ["negative score", { ...row.result_provenance, home_score: -1 }],
])("does not display a %s as a verified final", (_label, provenance) => {
  const invalid: Plan = { ...plan, payload: { ...plan.payload, contests: { canonical: { ...plan.payload.contests.canonical, game: { ...game, mapping_status: "ambiguous_identity" } } },
    rows: [{ ...row, result_provenance: provenance }] } };
  render(<SessionContext.Provider value={context}><GamehutResults plan={invalid} /></SessionContext.Provider>);
  expand();
  expect(screen.getByRole("img", { name: "Moneyline: 1 agreement edges" })).toHaveAccessibleDescription(/Raima result: Unavailable, Final unavailable/);
  expect(screen.getByRole("img", { name: "Spread: 1 agreement edges" })).toHaveAccessibleDescription(/Raima result: Unavailable, Final unavailable/);
});

it("rejects conflicting verified finals and invalid current quote times", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({
    game: { ...game, canonical_contest_id: "canonical" }, quotes: [{ ...current, snapshot_timestamp: "not a date" }],
  }))));
  const conflicting: Plan = { ...plan, payload: { ...plan.payload, rows: [
    { ...row, model_net: "not money" },
    { ...row, key: "r2", result_provenance: { ...row.result_provenance, home_score: 30, away_score: 21 } },
  ] } };
  render(<SessionContext.Provider value={context}><GamehutResults plan={conflicting} /></SessionContext.Provider>);
  expand();
  expect(await screen.findByText(/invalid timestamps or identities/)).toBeInTheDocument();
  expect(screen.getByText(/Conflicting verified final scores/)).toBeInTheDocument();
  expect(screen.getByRole("img", { name: "Moneyline: 1 agreement edges" })).toHaveAccessibleDescription(/Raima result: Unavailable/);
  expect(screen.getByRole("img", { name: "Spread: 1 agreement edges" })).toHaveAccessibleDescription(/Raima result: Unavailable, Final unavailable/);
  expect(screen.getByText("Unavailable (invalid amount)")).toBeInTheDocument();
  expect(screen.getByLabelText("Comparison bookmakers")).toHaveValue("saved-saved-1");
});

it("keeps an explicitly chosen saved quote when current quotes finish loading", async () => {
  let resolveResponse!: (response: Response) => void;
  vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>((resolve) => { resolveResponse = resolve; })));
  render(<SessionContext.Provider value={context}><GamehutResults plan={plan} /></SessionContext.Provider>);
  expand();
  const select = screen.getByLabelText("Comparison bookmakers");
  await userEvent.selectOptions(select, "saved-saved-1");
  resolveResponse(new Response(JSON.stringify({ game: { ...game, canonical_contest_id: "canonical" }, quotes: [current] })));
  await screen.findByText("Current: New Book · " + new Date(current.snapshot_timestamp).toLocaleString());
  expect(select).toHaveValue("saved-saved-1");
});
