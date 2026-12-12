import { act, render as renderUI, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { AppRoutes } from "../App";
import { SlipProvider } from "../slip";
import type { InjuryListing } from "../playerintelApi";
import { PlayerIntel } from "./PlayerIntel";
import { SessionContext } from "../useSubscriberSession";

function render(ui: ReactNode) {
  return renderUI(<SessionContext.Provider value={{ session: null, expired: false, start: vi.fn(), signOut: vi.fn() }}>
    {ui}
  </SessionContext.Provider>);
}

const report = {
  signal_id: "one", player_name: "Alex Quarterback", team_name: "Harvard",
  status_normalized: "questionable" as const, confidence: "low", claim_state: "reported",
  observed_at: "2026-12-10T12:00:00Z", affected_game_date: null,
  evidence_quote: "Alex Quarterback is questionable for Saturday.",
  source_url: "https://collegefootballnews.com/injury", title: "College football injury report",
  warnings: ["automatically_approved", "publication_time_unverified", "low_confidence",
    "unconfirmed_report", "unresolved_game", "conflicting_reports", "stale_report"],
};
const listing: InjuryListing = {
  items: [report], has_more: false, schedule: "00:00, 06:00, 12:00, 18:00 UTC",
  notice: "Automatically approved source reports, not independently verified medical facts.",
};
const response = (data = listing) => new Response(JSON.stringify(data));
afterEach(() => { vi.unstubAllGlobals(); vi.clearAllMocks(); window.history.replaceState(null, "", "/"); });

it("uses the public React route and shared shell, with all caveats after the cards", async () => {
  const fetcher = vi.fn().mockResolvedValue(response());
  vi.stubGlobal("fetch", fetcher);
  render(<SlipProvider><MemoryRouter initialEntries={["/playerintel"]}><AppRoutes /></MemoryRouter></SlipProvider>);
  expect(screen.getByRole("navigation", { name: "Main" })).toContainElement(
    screen.getByRole("link", { name: "PlayerIntel" }),
  );
  expect(within(screen.getByRole("navigation", { name: "Main" })).getAllByRole("link").map((link) => link.textContent))
    .toEqual(["Gameintel", "PlayerIntel", "Gametime", "Gameplan", "Gamehut", "Track record"]);
  expect(screen.getByRole("button", { name: "Dark theme" })).toBeVisible();
  expect(screen.getByText("College football injury and availability reports")).toBeVisible();
  expect(screen.getByText("Mike - GameIntel · Liwei - MarketIntel · Dilzafer - NewsAggregator"))
    .toHaveClass("ml-auto", "text-right");
  expect(screen.getByText("Pavlos - BookMaker · Raima - GameResult")).toHaveClass("ml-auto", "text-right");
  const card = await screen.findByRole("article", { name: "Alex Quarterback - Harvard" });
  expect(card).toHaveClass("bg-card", "border-line", "rounded-2xl");
  expect(within(card).getByText("Reported status: questionable")).toBeVisible();
  expect(within(card).getByRole("link", { name: report.title })).toHaveAttribute("href", report.source_url);
  const notes = screen.getByRole("region", { name: "PlayerIntel notes" });
  expect(card.compareDocumentPosition(notes) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(within(card).queryByText(/low.confidence|unconfirmed|conflicting|seven days|unverified|automatically approved/i)).not.toBeInTheDocument();
  expect(notes).toHaveTextContent(listing.notice);
  expect(notes).toHaveTextContent("Confidence: low; claim: reported.");
  for (const text of ["Low-confidence", "conflicting player statuses", "seven days old", "publication time is unverified",
    "affected game could not be resolved", "claim is unconfirmed", "Game date not stated"]) {
    expect(notes).toHaveTextContent(text);
  }
  const reference = within(card).getByRole("link", { name: "Notes for Alex Quarterback" });
  expect(reference).toHaveAttribute("href", "#player-note-1");
  expect(within(notes).getByText("Disclaimer").closest("details")).not.toHaveAttribute("open");
  expect(document.querySelector("#player-note-1")).not.toBeVisible();
  await userEvent.click(reference);
  expect(document.querySelector("#player-note-1")).toBeVisible();
  expect(document.querySelector("#player-note-1")).toHaveTextContent("Alex Quarterback - Harvard");
  const [url, options] = fetcher.mock.calls[0];
  expect(url).toBe("/api/playerintel/injuries?limit=25&offset=0");
  expect(options).toMatchObject({ cache: "no-store" });
  expect(options.headers).toBeUndefined();
  expect(screen.queryByText("Log in to use PlayerIntel")).not.toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "askDilzafer upcoming games" })).not.toBeInTheDocument();
});

it("submits trimmed filters, pages only applied filters and resets pagination on a new search", async () => {
  const fetcher = vi.fn().mockImplementation(() => Promise.resolve(response({ ...listing, has_more: true })));
  vi.stubGlobal("fetch", fetcher);
  render(<PlayerIntel />);
  await screen.findByRole("article");
  await userEvent.type(screen.getByLabelText("Player"), " Alex ");
  await userEvent.type(screen.getByLabelText("Team"), " Harvard ");
  await userEvent.selectOptions(screen.getByLabelText("Status"), "questionable");
  await userEvent.click(screen.getByRole("button", { name: "Search" }));
  await waitFor(() => expect(fetcher.mock.lastCall?.[0]).toBe(
    "/api/playerintel/injuries?limit=25&offset=0&player=Alex&team=Harvard&status=questionable",
  ));
  await screen.findByRole("article");
  await userEvent.type(screen.getByLabelText("Player"), "Draft");
  await userEvent.click(screen.getByRole("button", { name: "Next" }));
  await waitFor(() => expect(fetcher.mock.lastCall?.[0]).toContain("offset=25&player=Alex&team=Harvard"));
  expect(await screen.findByText("Reports 26–26")).toBeVisible();
  expect(screen.getByRole("link", { name: "Notes for Alex Quarterback" })).toHaveAttribute("href", "#player-note-26");
  await userEvent.click(screen.getByRole("button", { name: "Search" }));
  await waitFor(() => expect(fetcher.mock.lastCall?.[0]).toContain("offset=0&player=Alex+Draft"));
});

it("shows an empty state and keeps limitations in the footnotes", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response({ ...listing, items: [] })));
  render(<PlayerIntel />);
  expect(await screen.findByText("No injury reports")).toBeVisible();
  expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();
  expect(screen.getByRole("region", { name: "PlayerIntel notes" })).toHaveTextContent(listing.notice);
});

it("places chat disclaimers and answer warnings in the page footnote and clears them with chat", async () => {
  const game = { game_id: "future", home_team: "Home U", away_team: "Away U",
    commence_time: new Date(Date.now() + 86400000).toISOString() };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.startsWith("/api/playerintel/")) return response();
    if (url.includes("gameday/games?")) return new Response(JSON.stringify({ items: [game] }));
    if (url === "/api/subscriber/coach-analysis") return new Response(JSON.stringify({
      game_id: "future", analysis: "Home U is projected ahead.", coach: null,
      injuries: { game_id: "future", answer: "No evidence", insufficient_evidence: true, notice: "News notice", citations: [] },
      sources: { gameintel_match: null, gameintel_projection: null, liwei_forecast: {}, liwei_as_of: "now",
        pavlos_bookmaker_quote: null },
    }));
    throw new Error(`Unexpected request: ${url}`);
  }));
  renderUI(<SessionContext.Provider value={{
    session: { subscriber_id: "subscriber", display_name: "subscriber", credential: "test",
      session_expires_at: Date.now() / 1000 + 3600 },
    expired: false, start: vi.fn(), signOut: vi.fn(),
  }}><PlayerIntel /></SessionContext.Provider>);
  await userEvent.selectOptions(await screen.findByLabelText("Upcoming matchup"), "future");
  const chat = screen.getByRole("region", { name: "askDilzafer for Away U at Home U" });
  const notes = screen.getByRole("region", { name: "PlayerIntel notes" });
  expect(within(chat).queryByText("Disclaimer")).not.toBeInTheDocument();
  expect(notes).toHaveTextContent("Educational analysis, not a wager recommendation.");
  expect(within(notes).getByText("Disclaimer").closest("details")).not.toHaveAttribute("open");
  await userEvent.type(within(chat).getByLabelText("Ask Dilzafer"), "Who wins?");
  await userEvent.click(within(chat).getByRole("button", { name: "Ask Dilzafer" }));
  expect(await within(chat).findByText("Home U is projected ahead.")).toBeVisible();
  expect(notes).toHaveTextContent("Answer 1: Insufficient cited player-news evidence.");
  expect(notes).toHaveTextContent("Answer 1: News notice");
  await userEvent.click(within(notes).getByText("Disclaimer"));
  expect(within(notes).getByText("Answer 1: News notice")).toBeVisible();
  await userEvent.click(within(chat).getByRole("button", { name: "Clear chat" }));
  expect(notes).not.toHaveTextContent("Answer 1: News notice");
  await userEvent.selectOptions(screen.getByLabelText("Upcoming matchup"), "");
  expect(notes).not.toHaveTextContent("Educational analysis, not a wager recommendation.");
});

it("shows service failures explicitly, clears cards, and retries", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(new Response("", { status: 503 })).mockResolvedValueOnce(response()));
  render(<PlayerIntel />);
  expect(await screen.findByRole("alert")).toHaveTextContent("HTTP 503");
  expect(screen.queryByRole("article")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("article")).toBeVisible();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});

it.each(["https://evil.example/report", "javascript:alert(1)", "https://collegefootballnews.com.evil.example/report", "not a URL"])(
  "rejects unsafe source links: %s", async (source_url) => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response({ ...listing, items: [{ ...report, source_url }] })));
    render(<PlayerIntel />);
    expect(await screen.findByRole("alert")).toHaveTextContent("invalid source link");
    expect(screen.queryByRole("article")).not.toBeInTheDocument();
  },
);

it("rejects malformed success payloads rather than showing an empty success", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response('{"items": null}')));
  render(<PlayerIntel />);
  expect(await screen.findByRole("alert")).toHaveTextContent("invalid report listing");
});

it("reports invalid JSON and network failures with retry controls", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(new Response("<html>not JSON</html>"))
    .mockRejectedValueOnce(new TypeError("fetch failed")));
  render(<PlayerIntel />);
  expect(await screen.findByRole("alert")).toHaveTextContent("invalid report listing");
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Check your connection");
});

it("aborts superseded loads and ignores their late responses", async () => {
  let resolveFirst!: (value: Response) => void;
  const fetcher = vi.fn().mockImplementationOnce(() => new Promise<Response>((resolve) => { resolveFirst = resolve; }))
    .mockResolvedValueOnce(response({ ...listing, items: [{ ...report, player_name: "New Player" }] }));
  vi.stubGlobal("fetch", fetcher);
  render(<PlayerIntel />);
  await userEvent.type(screen.getByLabelText("Player"), "New Player");
  await userEvent.click(screen.getByRole("button", { name: "Search" }));
  expect(await screen.findByRole("article", { name: "New Player - Harvard" })).toBeVisible();
  expect(fetcher.mock.calls[0][1].signal.aborted).toBe(true);
  await act(async () => { resolveFirst(response()); });
  expect(screen.queryByRole("article", { name: "Alex Quarterback - Harvard" })).not.toBeInTheDocument();
});
