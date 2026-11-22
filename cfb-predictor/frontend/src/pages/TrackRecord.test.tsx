import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AppRoutes } from "../App";
import type { BetStats, ModelStats, Performance } from "../api";
import { SlipProvider } from "../slip";

const model = (mae: number, market: number, games: number): ModelStats => ({ games, model_mae: mae, market_mae: market, ats_win_pct: 0.5 });
const stats = (w: number, l: number, staked: number, profit: number): BetStats => ({
  record: { win: w, loss: l, push: 0, pending: 0 }, staked, pending_staked: 0, profit,
  roi: staked ? Math.round((profit / staked) * 1000) / 1000 : null, beat_closing_line_pct: 0.6,
});

function season(): Performance {
  return {
    season: 2026,
    weeks: [
      { week: 9, graded: true, complete: true, ...stats(3, 2, 150, 16.4), model: model(12.6, 11.0, 40) },
      { week: 10, graded: true, complete: false, ...stats(1, 3, 120, -46.5), model: model(14.1, 12.3, 35) },
      { week: 11, graded: false, bets: 3, total_staked: 90 },
    ],
    totals: { ...stats(4, 5, 270, -30.1), model: { games: 75, model_mae: 13.3, market_mae: 11.6, ats_win_pct: 0.493 } },
  };
}

type Reply = { status?: number; body: unknown } | Error;

function fakeApi(replies: Record<string, Reply[]>) {
  const calls: { path: string; method: string; code: string | null; body: unknown }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit = {}) => {
    const path = url.replace(/^\/api/, "");
    calls.push({ path, method: init.method ?? "GET", code: new Headers(init.headers).get("X-Access-Code"),
      body: init.body ? JSON.parse(String(init.body)) : null });
    const reply = replies[path.split("?")[0]]?.shift();
    if (!reply) throw new Error(`unexpected call to ${path}`);
    if (reply instanceof Error) throw reply;
    return new Response(JSON.stringify(reply.body), { status: reply.status ?? 200 });
  }));
  return calls;
}

function renderTrack() {
  return render(
    <SlipProvider>
      <MemoryRouter initialEntries={["/track"]}>
        <AppRoutes />
      </MemoryRouter>
    </SlipProvider>,
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("Track record", () => {
  it("shows the season's numbers, the profit chart and every locked week", async () => {
    const calls = fakeApi({ "/performance": [{ body: season() }] });
    renderTrack();
    expect(screen.getByLabelText("Loading the track record")).toBeInTheDocument();

    expect(await screen.findByText("−11.1%")).toBeInTheDocument();
    expect(screen.getByText("−$30.1 on $270 staked")).toBeInTheDocument();
    expect(screen.getByText("4–5–0")).toBeInTheDocument();
    expect(screen.getByText("13.3 / 11.6")).toBeInTheDocument();
    expect(screen.getByText(/model 49% against the spread in 75 games/)).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /week 9 \+\$16\.4, week 10 −\$30\.1/ })).toBeInTheDocument();
    expect(calls[0].path).toBe("/performance?season=2026");

    const rows = within(screen.getByRole("table")).getAllByRole("row").slice(1) as HTMLTableRowElement[];
    expect(rows.map((r) => r.cells[0].textContent)).toEqual(["11", "10partly graded", "9"]);
    expect(rows[0]).toHaveTextContent("Locked: 3 bets, $90 staked · waiting for final scores");
    expect(rows[1]).toHaveTextContent("−$46.5");
    expect(rows[2]).toHaveTextContent("+$16.4");
  });

  it("grades the locked weeks with the access code and shows the new record", async () => {
    const graded = season();
    graded.weeks[2] = { week: 11, graded: true, complete: true, ...stats(2, 1, 90, 25), model: model(11, 10, 38) };
    const calls = fakeApi({ "/performance": [{ body: season() }], "/grade": [{ status: 401, body: {} }, { body: graded }] });
    renderTrack();
    await userEvent.click(await screen.findByRole("button", { name: "Update results" }));
    await userEvent.type(await screen.findByLabelText("Access code"), "secret");
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(await screen.findByText("+$25")).toBeInTheDocument();
    expect(screen.queryByText(/waiting for final scores/)).not.toBeInTheDocument();
    const grade = calls.filter((c) => c.path === "/grade");
    expect(grade.map((c) => c.code)).toEqual([null, "secret"]);
    expect(grade[1]).toMatchObject({ method: "POST", body: { season: 2026 } });
  });

  it("shows a grading failure without losing the record", async () => {
    fakeApi({ "/performance": [{ body: season() }], "/grade": [{ status: 502, body: { detail: "Upstream service error: CFBD timed out" } }] });
    renderTrack();
    await userEvent.click(await screen.findByRole("button", { name: "Update results" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("CFBD timed out");
    expect(screen.getByText("4–5–0")).toBeInTheDocument();
  });

  it("explains how to start when nothing is locked", async () => {
    fakeApi({ "/performance": [{ body: { season: 2026, weeks: [], totals: { ...stats(0, 0, 0, 0), model: model(0, 0, 0) } } }] });
    renderTrack();
    expect(await screen.findByText("No locked weeks yet")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Update results" })).not.toBeInTheDocument();
  });

  it("offers a retry when the record can't be read", async () => {
    fakeApi({ "/performance": [{ status: 502, body: { detail: "Could not read saved plans" } }, { body: season() }] });
    renderTrack();
    await userEvent.click(within(await screen.findByRole("alert")).getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("4–5–0")).toBeInTheDocument();
  });
});
