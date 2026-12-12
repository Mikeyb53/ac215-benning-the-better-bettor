import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AppRoutes } from "../App";
import type { Allocation, Week } from "../api";
import { SlipProvider } from "../slip";
import { sampleWeek } from "../test/fixtures";

type Reply = { status?: number; body: unknown };

function fakeApi(replies: Record<string, Reply[]>) {
  const calls: { path: string; code: string | null; body: Record<string, unknown> }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit = {}) => {
    const path = url.replace(/^\/api/, "");
    calls.push({ path, code: new Headers(init.headers).get("X-Access-Code"), body: JSON.parse(String(init.body)) });
    const reply = replies[path]?.shift();
    if (!reply) throw new Error(`unexpected call to ${path}`);
    return new Response(JSON.stringify(reply.body), { status: reply.status ?? 200 });
  }));
  return calls;
}

function allocation(week: Week): Allocation {
  const [osu, ore] = week.opportunities;
  return {
    bankroll: 1000, settings: { kelly_multiplier: 0.25, max_bet_pct: 0.03, max_total_pct: 0.15, include_caution: true },
    bets: [{ ...osu, stake: 30, to_win: 27.27, expected_profit: 1.83 }, { ...ore, stake: 25, to_win: 22.73, expected_profit: 3.7 }],
    total_staked: 55, pct_of_bankroll: 0.055, expected_profit: 5.53,
    prob_losing_week: 0.42, profit_10th_percentile: -55, profit_90th_percentile: 50,
  };
}

function renderSlip(week: Week | null = sampleWeek(), ids = [1, 2]) {
  return render(
    <SlipProvider initialWeek={week} initialGameIds={ids}>
      <MemoryRouter initialEntries={["/slip"]}>
        <AppRoutes />
      </MemoryRouter>
    </SlipProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("Bet slip", () => {
  it("says what to do when the slip is empty", () => {
    renderSlip(sampleWeek(), []);
    expect(screen.getByText("Your bet slip is empty")).toBeInTheDocument();
    renderSlip(null, []);
    expect(screen.getAllByText("Your bet slip is empty")).toHaveLength(2);
  });

  it("suggests stakes, summarizes the week, and locks the plan", async () => {
    const week = sampleWeek();
    const calls = fakeApi({ "/allocate": [{ body: allocation(week) }],
      "/lock": [{ body: { path: "weeks/2026/week-12/plan.json", bets: 2, total_staked: 55, excluded_started: [] } }] });
    renderSlip(week);

    const lockButton = screen.getByRole("button", { name: "Lock plan for Week 12" });
    expect(lockButton).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Suggest stakes" }));

    const summary = await screen.findByRole("region", { name: "If you bet this plan" });
    expect(within(summary).getByText("$55")).toBeInTheDocument();
    expect(within(summary).getByText("staked of $150 cap")).toBeInTheDocument();
    expect(within(summary).getByText("42%")).toBeInTheDocument();
    expect(within(summary).getByText(/between −\$55 and \$50/)).toBeInTheDocument();
    expect(screen.getByText("$30")).toBeInTheDocument();
    expect(calls[0].body).toMatchObject({ bankroll: 1000, kelly_multiplier: 0.25, max_bet_pct: 0.03, max_total_pct: 0.15,
      include_caution: true });
    expect((calls[0].body.opportunities as unknown[]).length).toBe(2);

    await userEvent.click(lockButton);
    expect(await screen.findByRole("heading", { name: "Plan locked" })).toBeInTheDocument();
    expect(screen.getByText(/2 bets, \$55 staked/)).toBeInTheDocument();
    expect(calls[1].body).toEqual({ week, allocation: allocation(week) });
    expect(screen.getByRole("link", { name: /Bet slip/ })).toHaveTextContent("0");
  });

  it("asks for stakes again after a setting changes", async () => {
    const week = sampleWeek();
    const calls = fakeApi({ "/allocate": [{ body: allocation(week) }, { body: allocation(week) }] });
    renderSlip(week);
    await userEvent.click(screen.getByRole("button", { name: "Suggest stakes" }));
    await screen.findByRole("region", { name: "If you bet this plan" });

    await userEvent.selectOptions(screen.getByLabelText("Kelly sizing"), "0.5");
    expect(screen.queryByRole("region", { name: "If you bet this plan" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Lock plan for Week 12" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Suggest stakes" }));
    await screen.findByRole("region", { name: "If you bet this plan" });
    expect(calls[1].body.kelly_multiplier).toBe(0.5);
  });

  it("removes a bet from the slip", async () => {
    renderSlip();
    await userEvent.click(screen.getByRole("button", { name: "Remove Washington −3.5 (−110)" }));
    expect(screen.getAllByRole("article")).toHaveLength(1);
  });

  it("explains that a week can be locked only once", async () => {
    const week = sampleWeek();
    fakeApi({ "/allocate": [{ body: allocation(week) }],
      "/lock": [{ status: 409, body: { detail: "Week 12 is already locked; a locked plan can't be changed." } }] });
    renderSlip(week);
    await userEvent.click(screen.getByRole("button", { name: "Suggest stakes" }));
    await userEvent.click(await screen.findByRole("button", { name: "Lock plan for Week 12" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Week 12 is already locked");
  });

  it("asks for the access code to lock, then sends it", async () => {
    const week = sampleWeek();
    const calls = fakeApi({ "/allocate": [{ body: allocation(week) }],
      "/lock": [{ status: 401, body: {} }, { body: { path: "p", bets: 2, total_staked: 55, excluded_started: [] } }] });
    renderSlip(week);
    await userEvent.click(screen.getByRole("button", { name: "Suggest stakes" }));
    await userEvent.click(await screen.findByRole("button", { name: "Lock plan for Week 12" }));
    await userEvent.type(await screen.findByLabelText("Access code"), "secret");
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByRole("heading", { name: "Plan locked" })).toBeInTheDocument();
    expect(calls[2].code).toBe("secret");
  });

  it("warns about games that are about to kick off", () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-11-21T16:30:00Z"));     // half an hour before Ohio State's kickoff
    renderSlip();
    const note = screen.getByRole("note");
    expect(note).toHaveTextContent("Michigan at Ohio State starts within the hour");
    const disclaimer = screen.getByText("Disclaimer").closest("details");
    expect(disclaimer).not.toHaveAttribute("open");
    expect(disclaimer).toHaveTextContent("Paper picks: this tracks the model, it isn’t advice.");
    expect(screen.getByRole("button", { name: "Lock plan for Week 12" }).compareDocumentPosition(disclaimer!)
      & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
});
