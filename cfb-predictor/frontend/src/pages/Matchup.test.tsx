import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AppRoutes } from "../App";
import type { Matchup, Week } from "../api";
import { SlipProvider } from "../slip";
import { sampleWeek } from "../test/fixtures";

const matchup: Matchup = {
  predicted_score: { "Ohio State": 28.9, Michigan: 22.6 },
  predicted_range_50: { "Ohio State": [21, 33], Michigan: [18, 30] },
  odds: { provider: "DraftKings", as_of: "2026-11-21T09:00:00+00:00", home_spread: -3.5, home_moneyline: -165, away_moneyline: 140 },
  betting_analysis: {
    predicted_margin_home: 6.3,
    margin_sd: 17.05,
    spread: { home_spread: -3.5, edge_points: 2.8, pick: "Ohio State", pick_line: -3.5, cover_prob: 0.556, "expected_value_per_$1": 0.061 },
    model_home_win_prob: 0.58,
    moneyline: { market_home_win_prob_no_vig: 0.6, market_away_win_prob_no_vig: 0.4, pick: "Michigan", price: 140,
      win_prob: 0.42, "expected_value_per_$1": -0.152 },
  },
  coach_topics: ["model_edge", "expected_value"],
  news: { "Ohio State": [{ date: "2026-11-19", title: "Buckeyes list QB as probable", url: "https://example.com/qb", snippet: "…" }], Michigan: [] },
  context: "Matchup: Michigan at Ohio State",
};

const sse = (...events: [string, unknown][]) => events.map(([e, d]) => `event: ${e}\ndata: ${JSON.stringify(d)}\n\n`).join("");

type Reply = { status?: number; body: string };

function fakeApi(replies: Record<string, Reply[]>) {
  const calls: { path: string; body: Record<string, unknown> }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit = {}) => {
    const path = url.replace(/^\/api/, "");
    calls.push({ path, body: init.body ? JSON.parse(String(init.body)) : null });
    const reply = replies[path]?.shift();
    if (!reply) throw new Error(`unexpected call to ${path}`);
    return new Response(reply.body, { status: reply.status ?? 200 });
  }));
  return calls;
}

function renderAt(url: string, week: Week | null = null) {
  return render(
    <SlipProvider initialWeek={week}>
      <MemoryRouter initialEntries={[url]}>
        <AppRoutes />
      </MemoryRouter>
    </SlipProvider>,
  );
}

const URL = "/matchup?home=Ohio+State&away=Michigan";

afterEach(() => vi.unstubAllGlobals());

describe("Matchup", () => {
  it("shows the numbers, streams the analysis, and answers a follow-up", async () => {
    const calls = fakeApi({
      "/predict/stream": [{ body: sse(["matchup", matchup], ["delta", { text: "**Prediction narrative.** " }],
        ["delta", { text: "Ohio State by about 6." }], ["done", {}]) }],
      "/ask": [{ body: sse(["delta", { text: "The market " }], ["delta", { text: "prices in the QB news." }], ["done", {}]) }],
    });
    renderAt(URL);

    expect(await screen.findByText("Ohio State by 6.3")).toBeInTheDocument();
    expect(screen.getByText("28.9")).toBeInTheDocument();
    expect(screen.getByText("50% range 18–30")).toBeInTheDocument();
    expect(screen.getByText("Ohio State −3.5")).toBeInTheDocument();
    expect(screen.getByText("+6.1%")).toBeInTheDocument();
    expect(screen.getByText("−15.2%")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Buckeyes list QB as probable/ })).toHaveAttribute("href", "https://example.com/qb");
    expect(screen.getByText("Guide: Expected value")).toBeInTheDocument();

    const coach = screen.getByRole("complementary", { name: "Betting coach" });
    expect(await within(coach).findByText("Ohio State by about 6.", { exact: false })).toBeInTheDocument();
    expect(calls[0].body).toEqual({ home_team: "Ohio State", away_team: "Michigan", season: 2026 });

    await userEvent.type(within(coach).getByLabelText("Ask a question about this game"), "Why the gap?");
    await userEvent.click(within(coach).getByRole("button", { name: "Send" }));
    expect(await within(coach).findByText("The market prices in the QB news.")).toBeInTheDocument();
    expect(within(coach).getByText("Why the gap?")).toBeInTheDocument();
    expect(calls[1].body).toEqual({
      context: "Matchup: Michigan at Ohio State",
      history: [{ role: "assistant", content: "**Prediction narrative.** Ohio State by about 6." }],
      question: "Why the gap?",
    });
  });

  it("colors the helmets from the loaded week, and leaves them neutral without it", async () => {
    const stream = () => ({ body: sse(["matchup", matchup], ["done", {}]) });
    const shells = () => Array.from(document.querySelectorAll("section svg > g > path:first-child"))
      .map((p) => p.getAttribute("fill"));

    fakeApi({ "/predict/stream": [stream()] });
    const { unmount } = renderAt(URL, sampleWeek());
    await screen.findByText("28.9");
    expect(shells()).toEqual(["#00274c", "#ba0c2f"]);      // Michigan, Ohio State
    unmount();

    fakeApi({ "/predict/stream": [stream()] });
    renderAt(URL);
    await screen.findByText("28.9");
    expect(shells()).toEqual(["#D9CDB9", "#D9CDB9"]);
  });

  it("explains when an older API does not provide margin uncertainty", async () => {
    const oldAnalysis = { ...matchup.betting_analysis, margin_sd: undefined };
    fakeApi({ "/predict/stream": [{ body: sse(["matchup", { ...matchup, betting_analysis: oldAnalysis }], ["done", {}]) }] });
    const { container } = renderAt(URL);
    expect(await screen.findByText(/Margin chart unavailable/)).toBeInTheDocument();
    expect(screen.getByText("28.9")).toBeInTheDocument();
    expect(container.querySelector('svg[aria-label^="Predicted margin"]')).toBeNull();
  });

  it("sends a suggested question with one click", async () => {
    const calls = fakeApi({
      "/predict/stream": [{ body: sse(["matchup", matchup], ["delta", { text: "Analysis." }], ["done", {}]) }],
      "/ask": [{ body: sse(["delta", { text: "Because." }], ["done", {}]) }],
    });
    renderAt(URL);
    await screen.findByText("Analysis.");
    await userEvent.click(screen.getByRole("button", { name: "What could go wrong with this pick?" }));
    expect(await screen.findByText("Because.")).toBeInTheDocument();
    expect(calls[1].body.question).toBe("What could go wrong with this pick?");
  });

  it("shows the API's message when the game can't be predicted", async () => {
    fakeApi({ "/predict/stream": [{ status: 404, body: JSON.stringify({ detail: "No stats for Ohio Stat" }) }] });
    renderAt("/matchup?home=Ohio+Stat&away=Michigan");
    expect(await screen.findByRole("alert")).toHaveTextContent("No stats for Ohio Stat");
  });

  it("keeps the numbers and offers a retry when the coach fails part way", async () => {
    fakeApi({ "/predict/stream": [{ body: sse(["matchup", matchup], ["delta", { text: "Ohio" }],
      ["error", { message: "The coach couldn't finish this analysis." }]) }] });
    renderAt(URL);
    expect(await screen.findByRole("alert")).toHaveTextContent("The coach couldn't finish this analysis.");
    expect(screen.getByText("28.9")).toBeInTheDocument();
  });

  it("asks for the access code when the server wants one", async () => {
    fakeApi({ "/predict/stream": [{ status: 401, body: "{}" }] });
    renderAt(URL);
    expect(await screen.findByRole("heading", { name: "Enter the access code" })).toBeInTheDocument();
  });

  it("explains what to do when no game was picked", () => {
    renderAt("/matchup");
    expect(screen.getByText("Pick a game first")).toBeInTheDocument();
  });
});
