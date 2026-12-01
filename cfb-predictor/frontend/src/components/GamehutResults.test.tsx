import { fireEvent, render, screen, within } from "@testing-library/react";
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
const context = { session: { subscriber_id: "s", credential: "fixture", session_expires_at: 4_000_000_000 }, expired: false, start: vi.fn(), signOut: vi.fn() };
afterEach(() => { vi.unstubAllGlobals(); vi.clearAllMocks(); });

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
  expect(compact).toHaveAccessibleDescription(/GI: Not saved, probability unavailable/);
  expect(compact).toHaveAccessibleDescription(/MI: Home U, probability unavailable/);
  expect(compact).toHaveAccessibleDescription(/GR: Home U, 21.0 \/ 24.0/);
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
    .toHaveAccessibleDescription(/MI: Home U, probability unavailable/);
  expect(within(cards[1]).getByRole("img", { name: "Moneyline: 0 agreement edges" }))
    .toHaveAccessibleDescription(/GR: Unavailable, Final unavailable/);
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
  expect(screen.getByRole("img", { name: "Moneyline: 3 agreement edges" })).toHaveAccessibleDescription(/MI pick: Home U/);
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
  expect(moneyline).toHaveAccessibleDescription(/GI pick: Unavailable/);
  expect(moneyline).toHaveAccessibleDescription(/GR result: Home U, 21.0 \/ 24.0/);
  expect(moneyline).toHaveAccessibleDescription(/bookmaker moneyline: \+170 \/ -200/);
  const spreadDiagram = within(card).getByRole("img", { name: "Spread: 1 agreement edges" });
  expect(spreadDiagram).toHaveAccessibleDescription(/MI pick: Away U/);
  expect(spreadDiagram).toHaveAccessibleDescription(/GR result: Home U, \+3.0 \/ -3.0 Total: 45.0/);
  const table = within(card).getByRole("table", { name: "Saved paper results · frozen quotes" });
  expect(within(table).getAllByRole("row")[1]).toHaveTextContent("MoneylineHome UModel picksaved—-150win$0.66");
  await userEvent.selectOptions(select, "saved-saved-1");
  expect(within(card).getByRole("img", { name: "Spread: 3 agreement edges" })).toHaveAccessibleDescription(/MI pick: Home U/);
  expect(within(table).getAllByRole("row")[1]).toHaveTextContent("MoneylineHome UModel picksaved—-150win$0.66");
});

it("uses saved quotes when current identity mismatches and never treats unverified scores as final", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({
    game: { ...game, canonical_contest_id: "other" }, quotes: [current],
  }))));
  const unverified: Plan = { ...plan, payload: { ...plan.payload, rows: [{ ...row, result_identity_method: null }] } };
  render(<SessionContext.Provider value={context}><GamehutResults plan={unverified} /></SessionContext.Provider>);
  expand();
  expect(await screen.findByText(/Current game identity does not match/)).toBeInTheDocument();
  expect(screen.getByLabelText("Comparison bookmakers")).toHaveValue("saved-saved-1");
  expect(screen.getByRole("img", { name: "Moneyline: 1 agreement edges" })).toHaveAccessibleDescription(/GR result: Unavailable, Final unavailable/);
  expect(screen.queryByText("21.0 / 24.0")).not.toBeInTheDocument();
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
  expect(await screen.findByText(/Eligible game not found/)).toBeInTheDocument();
  expect(screen.getByRole("img", { name: "Moneyline: 0 agreement edges" })).toHaveAccessibleDescription(/GR result: Tie, 21.0 \/ 21.0/);
  expect(screen.getByRole("img", { name: "Spread: 0 agreement edges" })).toHaveAccessibleDescription(/GR result: Tie, 0.0 \/ 0.0 Total: 42.0/);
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
  expect(screen.getByRole("img", { name: "Moneyline: 1 agreement edges" })).toHaveAccessibleDescription(/GR result: Unavailable, Final unavailable/);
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
  expect(screen.getByRole("img", { name: "Moneyline: 1 agreement edges" })).toHaveAccessibleDescription(/GR result: Unavailable/);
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
