import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { OddsHistory } from "./OddsHistory";
import type { Game } from "../api";
import type { GamedayDetail, Quote } from "../subscriberApi";

const quote: Quote = {
  bookmaker_key: "book-a", snapshot_timestamp: "2026-01-02T00:00:00Z",
  home_spread: -3, away_spread: 3, home_spread_price: -110, away_spread_price: -110,
  home_h2h_price: -140, away_h2h_price: 120,
  research_cover_probability: { home: 0.6, away: 0.3, push: 0.1 },
};
const detail: GamedayDetail = {
  game: { home_team: "H", away_team: "A", commence_time: "2026-01-04T00:00:00Z" },
  as_of: "2026-01-03T00:00:00Z",
  forecast: { status: "available", research_probability: {
    status: "research_only", method: "empirical", calibration_games: 120, warning: "unvalidated",
    moneyline: { home: 0.7, away: 0.28, push: 0.02 },
  } }, quotes: [quote], warnings: [],
};
const intel: Game = {
  game_id: 1, home_team: "H", away_team: "A", start_date: "2026-01-04T00:00:00Z",
  neutral_site: false, completed: false, odds: null, predicted_score: { H: 28, A: 24 }, predicted_range_50: {},
  betting_analysis: {
    predicted_margin_home: 4, margin_sd: 15, model_home_win_prob: 0.65, moneyline: null,
    spread: { home_spread: -3, edge_points: 1, pick: "H", pick_line: -3, cover_prob: 0.55, "expected_value_per_$1": 0 },
  },
};

it("loads older book observations and overlays only current, labeled model references", async () => {
  const request = vi.fn(async (path: string) => {
    const first = !path.includes("offset=");
    return {
      as_of: "2026-01-03T00:00:00Z", next_offset: first ? 1 : null, truncated: false,
      items: [{
        bookmaker_key: first ? "book-a" : "book-b",
        snapshot_timestamp: first ? "2026-01-02T00:00:00Z" : "2026-01-01T00:00:00Z",
        home_spread: -3, away_spread: 3, home_spread_price: -110, away_spread_price: -110,
        home_h2h_price: -140, away_h2h_price: 120,
      }],
    };
  });
  const { rerender } = render(<OddsHistory gameId="game" intel={intel} detail={detail} quote={quote} request={request} giModelWeight={0.5} />);
  expect(await screen.findByRole("img", { name: "Moneyline implied probability over time" })).toBeInTheDocument();
  const chart = screen.getByRole("img", { name: "Moneyline implied probability over time" });
  expect(chart).toHaveAttribute("fill", "var(--color-ink)");
  expect(chart.querySelector("polyline")).toHaveAttribute("stroke", "var(--chart-series-1)");
  expect(screen.getByText("Current Liwei home: 70.0% (long dashed)")).toBeInTheDocument();
  expect(screen.getByText("Current Mike home: 65.0% (long dashed)")).toBeInTheDocument();
  expect(screen.getByText("Current Mike home (blended): 51.3% (long dashed)")).toBeInTheDocument();
  expect(screen.getByText("Current Liwei home: 60.0% (long dashed)")).toBeInTheDocument();
  expect(screen.getByText(/not historical model forecasts/)).toBeInTheDocument();
  rerender(<OddsHistory gameId="game" intel={intel} detail={detail} quote={{ ...quote, home_spread: -4, away_spread: 4 }} request={request} giModelWeight={0.5} />);
  expect(screen.queryByText("Current Mike home (blended): 51.3% (long dashed)")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Load older observations" }));
  await waitFor(() => expect(request).toHaveBeenCalledTimes(2));
  expect(request.mock.calls[1][0]).toContain("offset=1&as_of=2026-01-03T00%3A00%3A00Z");
  expect(await screen.findAllByText(/book-b/)).not.toHaveLength(0);
});

it("surfaces and retries failures", async () => {
  const request = vi.fn()
    .mockRejectedValueOnce(new Error("History unavailable"))
    .mockResolvedValueOnce({ items: [], as_of: "2026-01-03T00:00:00Z", next_offset: null, truncated: false });
  render(<OddsHistory gameId="game" intel={intel} detail={detail} quote={quote} request={request} />);
  expect(await screen.findByRole("alert")).toHaveTextContent("History unavailable");
  expect(screen.getByText(/Current moneyline: Mike home 65.0%/)).toHaveTextContent("Liwei home 70.0%");
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByText("No historical observations available.")).toBeInTheDocument();
});
