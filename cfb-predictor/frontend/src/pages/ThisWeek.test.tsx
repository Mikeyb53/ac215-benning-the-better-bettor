import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AppRoutes } from "../App";
import { SlipProvider } from "../slip";
import { sampleWeek } from "../test/fixtures";

type Reply = { status?: number; body?: unknown } | Error;

/** Fakes the orchestrator: each path answers with the next reply in its list. */
function fakeApi(replies: Record<string, Reply[]>) {
  const calls: { path: string; code: string | null; body: unknown }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit = {}) => {
    const path = url.replace(/^\/api/, "");
    const headers = new Headers(init.headers);
    calls.push({ path, code: headers.get("X-Access-Code"), body: init.body ? JSON.parse(String(init.body)) : null });
    const reply = replies[path]?.shift();
    if (!reply) throw new Error(`unexpected call to ${path}`);
    if (reply instanceof Error) throw reply;
    return new Response(JSON.stringify(reply.body ?? {}), { status: reply.status ?? 200 });
  }));
  return calls;
}

function renderApp() {
  return render(
    <SlipProvider>
      <MemoryRouter initialEntries={["/"]}>
        <AppRoutes />
      </MemoryRouter>
    </SlipProvider>,
  );
}

const open = { body: { access_code_required: false, paper_mode: true } };

afterEach(() => vi.unstubAllGlobals());

describe("This Week", () => {
  it("labels legacy model probabilities and EV as uncalibrated paper testing", async () => {
    fakeApi({
      "/status": [{ body: { ...open.body, uncalibrated: true } }],
      "/week": [{ body: sampleWeek() }],
    });
    renderApp();
    await screen.findByRole("heading", { name: "Week 12 best bets" });
    expect(screen.getByText(/Legacy model with uncalibrated default settings/))
      .toHaveTextContent("Probabilities and EV are experimental, not validated estimates");
    expect(screen.getByText(/Legacy model with uncalibrated default settings/))
      .toHaveTextContent("Paper tracking only, not advice");
    const note = screen.getByText("Disclaimer").closest("details");
    expect(note).not.toHaveAttribute("open");
    expect(screen.getByText(/Legacy model with uncalibrated default settings/)).not.toBeVisible();
    await userEvent.click(screen.getByText("Disclaimer"));
    expect(screen.getByText(/Legacy model with uncalibrated default settings/)).toBeVisible();
    expect(screen.getByRole("heading", { name: "Week 12 best bets" }).compareDocumentPosition(note!)
      & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(note).toHaveClass("text-xs");
  });

  it("shows loading cards, then the week's games with bets first", async () => {
    fakeApi({ "/status": [open], "/week": [{ body: sampleWeek() }] });
    renderApp();
    expect(screen.getByLabelText("Loading this week’s games")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Gameintel" })).toHaveAttribute("href", "/");
    expect(screen.getByText("Gameintel · College football")).toBeInTheDocument();
    expect(screen.getByText("Weighing the Odds")).toBeInTheDocument();

    expect(await screen.findByRole("heading", { name: "Week 12 best bets" })).toBeInTheDocument();
    const cards = screen.getAllByRole("article");
    expect(cards.map((c) => c.getAttribute("aria-label"))).toEqual(
      ["Michigan at Ohio State", "Oregon at Washington", "Texas A&M at Texas"]);
    expect(within(cards[0]).getByText("+6.1% EV")).toBeInTheDocument();
    expect(within(cards[1]).getByText("Caution: far from market")).toBeInTheDocument();
    expect(within(cards[2]).getByRole("link", { name: "Details" }))
      .toHaveAttribute("href", "/matchup?home=Texas&away=Texas+A%26M");
    expect(screen.getByText(/Paper picks/)).toBeInTheDocument();
  });

  it("paints each helmet in its team's colors, and a neutral helmet when they're unknown", async () => {
    const week = sampleWeek();
    week.games[0].home_colors = null;        // Texas, with no colors from CFBD
    fakeApi({ "/status": [open], "/week": [{ body: week }] });
    renderApp();
    await screen.findByRole("heading", { name: "Week 12 best bets" });
    const shells = (card: HTMLElement) =>
      Array.from(card.querySelectorAll("svg > g > path:first-child")).map((p) => p.getAttribute("fill"));
    const cards = screen.getAllByRole("article");
    expect(shells(cards[0])).toEqual(["#00274c", "#ba0c2f"]);     // Michigan, then Ohio State
    expect(shells(cards[2])).toEqual(["#00274c", "#D9CDB9"]);     // Texas falls back to neutral
  });

  it("refreshes the stats when asked, saying it can take a few minutes", async () => {
    // The refresh answers only when the test says so, like a scrape that takes minutes.
    let finish = () => {};
    const refreshed = new Promise<void>((resolve) => { finish = resolve; });
    const weekBodies: unknown[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit = {}) => {
      if (url === "/api/status") return new Response(JSON.stringify(open.body));
      const body = JSON.parse(String(init.body));
      weekBodies.push(body);
      if (body.refresh) await refreshed;
      return new Response(JSON.stringify(sampleWeek()));
    }));
    renderApp();
    await screen.findByRole("heading", { name: "Week 12 best bets" });

    await userEvent.click(screen.getByRole("button", { name: "Refresh data" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Refreshing stats from College Football Data");
    expect(screen.getByRole("button", { name: "Refresh data" })).toBeDisabled();

    finish();
    expect(await screen.findByRole("heading", { name: "Week 12 best bets" })).toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(weekBodies.map((b) => (b as { refresh: boolean }).refresh)).toEqual([false, true]);
  });

  it("asks for the access code, then sends it with the request", async () => {
    const calls = fakeApi({
      "/status": [{ body: { access_code_required: true, paper_mode: false } }, { body: { access_code_required: true, paper_mode: false } }],
      "/week": [{ body: sampleWeek() }],
    });
    renderApp();
    await userEvent.type(await screen.findByLabelText("Access code"), "secret");
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(await screen.findByRole("heading", { name: "Week 12 best bets" })).toBeInTheDocument();
    expect(calls.find((c) => c.path === "/week")?.code).toBe("secret");
    expect(screen.queryByText(/Paper picks/)).not.toBeInTheDocument();
  });

  it("says so when the access code is wrong", async () => {
    sessionStorage.setItem("bettor-access-code", "wrong");
    fakeApi({ "/status": [open], "/week": [{ status: 401, body: { detail: "nope" } }] });
    renderApp();
    expect(await screen.findByText("That code isn’t right. Try again.")).toBeInTheDocument();
  });

  it("shows the API's error and retries on request", async () => {
    fakeApi({
      "/status": [open, open],
      "/week": [{ status: 502, body: { detail: "The ETL worker is not responding." } }, { body: sampleWeek() }],
    });
    renderApp();
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The ETL worker is not responding.");
    await userEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { name: "Week 12 best bets" })).toBeInTheDocument();
  });

  it("explains a network failure in plain words", async () => {
    fakeApi({ "/status": [new TypeError("Failed to fetch")] });
    renderApp();
    expect(await screen.findByRole("alert")).toHaveTextContent("Can't reach the Better Bettor API");
  });

  it("shows an empty state when the week has no games", async () => {
    fakeApi({ "/status": [open], "/week": [{ body: { ...sampleWeek(), games: [], opportunities: [] } }] });
    renderApp();
    expect(await screen.findByText("No games to show for this week")).toBeInTheDocument();
  });

  it("filters, searches, and adds bets to the slip", async () => {
    fakeApi({ "/status": [open], "/week": [{ body: sampleWeek() }] });
    renderApp();
    await screen.findByRole("heading", { name: "Week 12 best bets" });

    await userEvent.click(screen.getByRole("button", { name: "Caution 1" }));
    expect(screen.getAllByRole("article")).toHaveLength(1);
    await userEvent.click(screen.getByRole("button", { name: "All games 3" }));
    await userEvent.type(screen.getByPlaceholderText("Find a team"), "zzz");
    expect(screen.getByText("No games match")).toBeInTheDocument();
    await userEvent.clear(screen.getByPlaceholderText("Find a team"));

    const first = screen.getAllByRole("article")[0];
    await userEvent.click(within(first).getByRole("button", { name: "Add to slip" }));
    expect(within(first).getByRole("button", { name: "In slip ✓" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("link", { name: /Bet slip/ })).toHaveTextContent("1");
    expect(within(screen.getAllByRole("article")[2]).getByRole("button", { name: "Add to slip" })).toBeDisabled();
  });

  it("asks the API for the week picked", async () => {
    const calls = fakeApi({ "/status": [open, open], "/week": [{ body: sampleWeek() }, { body: { ...sampleWeek(), week: 9 } }] });
    renderApp();
    await screen.findByRole("heading", { name: "Week 12 best bets" });
    await userEvent.selectOptions(screen.getByLabelText("Week"), "9");
    expect(await screen.findByRole("heading", { name: "Week 9 best bets" })).toBeInTheDocument();
    expect(calls.filter((c) => c.path === "/week").map((c) => (c.body as { week: number | null }).week)).toEqual([null, 9]);
  });

  it("offers the bowls and playoff as postseason weeks", async () => {
    const calls = fakeApi({ "/status": [open, open], "/week": [{ body: sampleWeek() }, { body: { ...sampleWeek(), week: 22 } }] });
    renderApp();
    await screen.findByRole("heading", { name: "Week 12 best bets" });
    await userEvent.selectOptions(screen.getByLabelText("Week"), "Bowl week 2");
    expect(await screen.findByRole("heading", { name: "Bowl week 2 best bets" })).toBeInTheDocument();
    expect(calls.filter((c) => c.path === "/week").map((c) => (c.body as { week: number | null }).week)).toEqual([null, 22]);
  });
});
