import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { AskMike, UpcomingAskMike } from "./AskMike";
import { SessionContext, type SessionContextValue } from "../useSubscriberSession";

const game = { game_id: "future", home_team: "Home U", away_team: "Away U",
  commence_time: new Date(Date.now() + 86400000).toISOString() };
const context: SessionContextValue = {
  session: { subscriber_id: "one", display_name: "subscriber", credential: "user-token", session_expires_at: Date.now() / 1000 + 3600 },
  expired: false, start: vi.fn(), signOut: vi.fn(),
};
const injuries = {
  game_id: "future", answer: "Alex is reported questionable [1].",
  insufficient_evidence: false, notice: "Automatically approved, unverified player news.",
  citations: [{ document_id: "signal", player_name: "Alex", title: "Injury report",
    source_url: "https://collegefootballnews.com/injury", supporting_excerpt: "Alex is questionable.",
    warnings: ["low_confidence", "unresolved_game"] }],
};
const comparison = {
  game_id: "future", analysis: "Home U is projected ahead; the result is uncertain.", coach: "Coach analysis.",
  injuries, sources: {
    gameintel_match: { home: "Home U", away: "Away U", start_date: game.commence_time },
    gameintel_projection: { predicted_score: { "Home U": 27, "Away U": 24 } },
    liwei_forecast: { prediction: { away_points: 21, home_points: 28 } },
    liwei_as_of: "2026-12-11T00:00:00Z",
    pavlos_bookmaker_quote: { bookmaker_key: "book", snapshot_timestamp: "2026-12-11T00:00:00Z",
      away_spread: 3, home_spread: -3, away_h2h_price: 130, home_h2h_price: -150 },
  },
};
const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status });
afterEach(() => { vi.unstubAllGlobals(); vi.clearAllMocks(); });

it("keeps upcoming-game chat subscriber-only without fetching for signed-out readers", () => {
  const fetcher = vi.fn();
  vi.stubGlobal("fetch", fetcher);
  render(<SessionContext.Provider value={{ ...context, session: null }}><UpcomingAskMike /></SessionContext.Provider>);
  expect(screen.queryByRole("region", { name: "askDilzafer upcoming games" })).not.toBeInTheDocument();
  expect(screen.queryByText(/Log in with an approved subscriber/)).not.toBeInTheDocument();
  expect(fetcher).not.toHaveBeenCalled();
});

it("shows chat on sign-in and hides it again on sign-out", async () => {
  const fetcher = vi.fn().mockResolvedValue(json({ items: [game] }));
  vi.stubGlobal("fetch", fetcher);
  const view = render(<SessionContext.Provider value={{ ...context, session: null }}><UpcomingAskMike /></SessionContext.Provider>);
  view.rerender(<SessionContext.Provider value={context}><UpcomingAskMike /></SessionContext.Provider>);
  expect(await screen.findByLabelText("Upcoming matchup")).toBeVisible();
  expect(fetcher).toHaveBeenCalled();
  view.rerender(<SessionContext.Provider value={{ ...context, session: null }}><UpcomingAskMike /></SessionContext.Provider>);
  expect(screen.queryByRole("region", { name: "askDilzafer upcoming games" })).not.toBeInTheDocument();
});

it("starts with the placeholder and only two actions, sending the question and follow-up history", async () => {
  const fetcher = vi.fn().mockResolvedValueOnce(json({ items: [
    game, { ...game, game_id: "started", commence_time: "2020-01-01T00:00:00Z" },
  ] })).mockImplementation(() => Promise.resolve(json(comparison)));
  vi.stubGlobal("fetch", fetcher);
  render(<SessionContext.Provider value={context}><UpcomingAskMike /></SessionContext.Provider>);
  await userEvent.selectOptions(await screen.findByLabelText("Upcoming matchup"), "future");
  expect(screen.getAllByRole("option")).toHaveLength(2);
  const widget = screen.getByRole("region", { name: "askDilzafer for Away U at Home U" });
  const textarea = within(widget).getByLabelText("Ask Dilzafer");
  expect(textarea).toHaveAttribute("placeholder", "Who will be the winner in this contest?");
  expect(within(widget).getAllByRole("button")).toHaveLength(2);
  expect(within(widget).queryByText(/Mike - GameIntel/)).not.toBeInTheDocument();
  expect(widget.firstElementChild?.tagName).toBe("FORM");
  await userEvent.type(textarea, "Who will win?");
  await userEvent.click(within(widget).getByRole("button", { name: "Ask Dilzafer" }));
  expect(await screen.findByText(comparison.analysis)).toBeVisible();
  expect(fetcher.mock.calls[1][0]).toBe("/api/subscriber/coach-analysis");
  expect(JSON.parse(fetcher.mock.calls[1][1].body)).toEqual({ game_id: "future", question: "Who will win?", history: [] });
  expect(within(screen.getByRole("log")).getByRole("link", { name: /Alex/ })).toHaveAttribute("href", injuries.citations[0].source_url);
  const disclaimer = screen.getByText("Disclaimer").closest("details");
  expect(disclaimer).not.toHaveAttribute("open");
  expect(disclaimer).toHaveTextContent("low confidence, unresolved game");
  await userEvent.click(screen.getByText("Disclaimer"));
  expect(disclaimer).toHaveAttribute("open");
  await userEvent.type(textarea, "What about injuries?");
  await userEvent.click(within(widget).getByRole("button", { name: "Ask Dilzafer" }));
  await waitFor(() => expect(fetcher).toHaveBeenCalledTimes(3));
  expect(JSON.parse(fetcher.mock.calls[2][1].body).history).toEqual([
    { role: "user", content: "Who will win?" }, { role: "assistant", content: comparison.analysis },
  ]);
  await userEvent.click(within(widget).getByRole("button", { name: "Clear chat" }));
  expect(screen.getByRole("log")).toBeEmptyDOMElement();
});

it("preserves the selected bookmaker, projections and coach output", async () => {
  const fetcher = vi.fn().mockResolvedValue(json(comparison));
  vi.stubGlobal("fetch", fetcher);
  render(<SessionContext.Provider value={context}><AskMike game={game} bookmakerKey="book" /></SessionContext.Provider>);
  await userEvent.type(screen.getByLabelText("Ask Dilzafer"), "Who wins?");
  await userEvent.click(screen.getByRole("button", { name: "Ask Dilzafer" }));
  await screen.findByText(comparison.analysis);
  expect(JSON.parse(fetcher.mock.calls[0][1].body)).toMatchObject({ game_id: "future", bookmaker_key: "book", question: "Who wins?" });
  await userEvent.click(screen.getByText("Sources and projections"));
  expect(screen.getByText(/Unverified GameIntel match/)).toBeVisible();
  expect(screen.getByText(/21 away \/ 28 home/)).toBeVisible();
  expect(screen.getByText(/Away U 24 \/ Home U 27/)).toBeVisible();
  await userEvent.click(screen.getByText("GameIntel betting coach"));
  expect(screen.getByText("Coach analysis.")).toBeVisible();
});

it("waits for the Gametime bookmaker selection before allowing a question", async () => {
  const fetcher = vi.fn().mockResolvedValue(json(comparison));
  vi.stubGlobal("fetch", fetcher);
  const view = render(<SessionContext.Provider value={context}>
    <AskMike game={game} bookmakerStatus="loading" />
  </SessionContext.Provider>);
  await userEvent.type(screen.getByLabelText("Ask Dilzafer"), "Who wins?");
  expect(screen.getByRole("button", { name: "Ask Dilzafer" })).toBeDisabled();
  expect(screen.getByRole("status")).toHaveTextContent("Loading the selected bookmaker");
  view.rerender(<SessionContext.Provider value={context}>
    <AskMike game={game} bookmakerStatus="error" />
  </SessionContext.Provider>);
  expect(screen.getByRole("button", { name: "Ask Dilzafer" })).toBeDisabled();
  expect(screen.getByRole("status")).toHaveTextContent("Retry above");
  view.rerender(<SessionContext.Provider value={context}>
    <AskMike game={game} bookmakerStatus="ready" bookmakerKey="draftkings" />
  </SessionContext.Provider>);
  await userEvent.click(screen.getByRole("button", { name: "Ask Dilzafer" }));
  await screen.findByText(comparison.analysis);
  expect(JSON.parse(fetcher.mock.calls[0][1].body).bookmaker_key).toBe("draftkings");
});

it("renders matchup comparison tables with headers and data cells", async () => {
  const analysis = [
    "## What each source says",
    "",
    "| Source | Projected leader | Ole Miss / USC | Margin (home) | Total |",
    "|---|---|---|---|---|",
    "| GameIntel (Mike) | USC, slightly | 28.6 / 29.3 | -0.8 | 57.9 |",
    "| Liwei | Ole Miss | 30 / 27 | 3 | 57 |",
    "",
    "Predictions are uncertain.",
  ].join("\n");
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json({ ...comparison, analysis,
    coach: "| Market | Line |\n|---|---|\n| Spread | -3 |" })));
  render(<SessionContext.Provider value={context}><AskMike game={game} /></SessionContext.Provider>);
  await userEvent.type(screen.getByLabelText("Ask Dilzafer"), "Who wins?");
  await userEvent.click(screen.getByRole("button", { name: "Ask Dilzafer" }));
  expect(await screen.findByRole("heading", { name: "What each source says" })).toBeVisible();
  const table = screen.getAllByRole("table")[0];
  expect(within(table).getAllByRole("columnheader").map((cell) => cell.textContent))
    .toEqual(["Source", "Projected leader", "Ole Miss / USC", "Margin (home)", "Total"]);
  expect(within(table).getAllByRole("row")).toHaveLength(3);
  expect(within(table).getByRole("cell", { name: "28.6 / 29.3" })).toBeVisible();
  expect(within(table).getByRole("cell", { name: "Liwei" })).toBeVisible();
  expect(table.parentElement).toHaveClass("overflow-x-auto");
  await userEvent.click(screen.getByText("Sources and projections"));
  await userEvent.click(screen.getByText("GameIntel betting coach"));
  expect(screen.getAllByRole("table")).toHaveLength(2);
});

it("shows missing injury evidence without inventing reports", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json({ ...comparison,
    injuries: { ...injuries, insufficient_evidence: true, citations: [] } })));
  render(<SessionContext.Provider value={context}><AskMike game={game} /></SessionContext.Provider>);
  await userEvent.type(screen.getByLabelText("Ask Dilzafer"), "Who wins?");
  await userEvent.click(screen.getByRole("button", { name: "Ask Dilzafer" }));
  await screen.findByText(comparison.analysis);
  expect(screen.getByText(/Insufficient cited player-news evidence/)).not.toBeVisible();
  await userEvent.click(screen.getByText("Disclaimer"));
  expect(screen.getByText(/Insufficient cited player-news evidence/)).toBeVisible();
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
});

it.each([429, 503])("shows a retryable %s failure without losing the question", async (status) => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(json({ detail: "askDilzafer unavailable" }, status))
    .mockResolvedValueOnce(json(comparison)));
  render(<SessionContext.Provider value={context}><AskMike game={game} /></SessionContext.Provider>);
  await userEvent.type(screen.getByLabelText("Ask Dilzafer"), "Any player news?");
  await userEvent.click(screen.getByRole("button", { name: "Ask Dilzafer" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("askDilzafer unavailable");
  expect(screen.getByLabelText("Ask Dilzafer")).toHaveValue("Any player news?");
  await userEvent.click(screen.getByRole("button", { name: "Ask Dilzafer" }));
  expect(await screen.findByText(comparison.analysis)).toBeVisible();
});

it("clears the session when subscriber approval is revoked", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json({ detail: "Revoked" }, 403)));
  render(<SessionContext.Provider value={context}><AskMike game={game} /></SessionContext.Provider>);
  await userEvent.type(screen.getByLabelText("Ask Dilzafer"), "News?");
  await userEvent.click(screen.getByRole("button", { name: "Ask Dilzafer" }));
  await waitFor(() => expect(context.signOut).toHaveBeenCalledOnce());
});

it("rejects foreign citations and aborts in-flight chat when unmounted", async () => {
  let resolve!: (value: Response) => void;
  const fetcher = vi.fn().mockResolvedValueOnce(json({ ...comparison, injuries: { ...injuries,
    citations: [{ ...injuries.citations[0], source_url: "https://evil.example/report" }] } }))
    .mockImplementationOnce(() => new Promise<Response>((done) => { resolve = done; }));
  vi.stubGlobal("fetch", fetcher);
  const view = render(<SessionContext.Provider value={context}><AskMike game={game} /></SessionContext.Provider>);
  await userEvent.type(screen.getByLabelText("Ask Dilzafer"), "News?");
  await userEvent.click(screen.getByRole("button", { name: "Ask Dilzafer" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("invalid comparison or citation");
  await userEvent.click(screen.getByRole("button", { name: "Ask Dilzafer" }));
  view.unmount();
  expect(fetcher.mock.calls[1][1].signal.aborted).toBe(true);
  await act(async () => { resolve(json(comparison)); });
});
